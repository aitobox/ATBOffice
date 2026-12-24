# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Several canvases on one document: View > New Window (#789) and Split (#790).

A :class:`CanvasLink` gives its canvases one :class:`Document` and one undo history.
An edit made in one relays out once and is shown by the others. Undo steps are replayed
on the canvas used last, so a step recorded in a window that has closed since still
works in the window that is left.

A :class:`SplitPane` goes further: the pane of a split window shows the window's own
caret, selection and view options, and differs from its main canvas only in where it is
scrolled to. Commands act on the main canvas and so on whatever was picked in the pane.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject

from atboffice.core.undo import UndoService

if TYPE_CHECKING:
    from atboffice.modules.writer.models.document import Document
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

logger = logging.getLogger(__name__)


class CanvasLink:
    """The canvases that show one document."""

    def __init__(self, first: WriterCanvasView) -> None:
        self.doc: Document | None = first.doc
        self.history: UndoService = first.history
        self.canvases: list[WriterCanvasView] = []
        self.active: WriterCanvasView | None = None  # the canvas that last had the focus
        # Called with the canvas after one joined or left.
        self.listeners: list[Callable[[WriterCanvasView], None]] = []
        self._slots: dict[int, Any] = {}
        self._busy = False
        self._add(first)

    def _add(self, canvas: WriterCanvasView) -> None:
        self.canvases.append(canvas)
        canvas.link = self

        def slot(source: WriterCanvasView = canvas) -> None:
            self._show_edit(source)

        self._slots[id(canvas)] = slot
        canvas.controller.document_modified.connect(slot)

    def join(self, canvas: WriterCanvasView) -> None:
        """Show this link's document in ``canvas``, dropping the one it had."""
        if canvas in self.canvases or self.doc is None:
            return
        canvas.set_document(self.doc)
        canvas.history.deleteLater()
        canvas.history = self.history
        self._add(canvas)
        self._notify(canvas)

    def leave(self, canvas: WriterCanvasView) -> None:
        """Take ``canvas`` out, with a new history; the document stays with the others."""
        if canvas not in self.canvases:
            return
        self.canvases.remove(canvas)
        canvas.controller.document_modified.disconnect(self._slots.pop(id(canvas)))
        canvas.link = None
        if self.active is canvas:
            self.active = None
        if self.canvases:
            canvas.left_links.append(self)
            if self.history.parent() is canvas:
                self.history.setParent(self.canvases[0])
            canvas.history = UndoService(canvas)
        else:
            self.doc = None  # a canvas that left earlier may still hold this link
        self._notify(canvas)

    def _notify(self, canvas: WriterCanvasView) -> None:
        for listener in list(self.listeners):
            listener(canvas)

    def _show_edit(self, source: WriterCanvasView) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            for canvas in list(self.canvases):
                if canvas is not source:
                    canvas.follow_edit(source)
        finally:
            self._busy = False


def link_canvases(first: WriterCanvasView, other: WriterCanvasView) -> CanvasLink:
    """Show ``first``'s document in ``other`` as well."""
    link = first.link or CanvasLink(first)
    link.join(other)
    return link


#: View options and modes a split pane shares with its main canvas.
_CANVAS_STATE = (
    "show_formatting_marks",
    "show_crop_marks",
    "show_gridlines",
    "revision_view",
    "show_comments",
    "show_ins_del",
    "show_formatting_changes",
    "format_painter_props",
    "format_painter_sticky",
    "table_pen",
    "shape_tool",
    "crop_mode",
    "wrap_points_mode",
    "reading_pages",
    "hf_edit_kind",
    "_hf_body_pos",
    "_float_sel",
    "_float_more",
    "_object_select_mode",
)
_CONTROLLER_STATE = ("pending_r_pr", "overtype", "extend_mode", "hf_page", "revision_author")

_SYNC_EVENTS = frozenset(
    {
        QEvent.Type.Paint,
        QEvent.Type.KeyPress,
        QEvent.Type.InputMethod,
        QEvent.Type.MouseButtonPress,
        QEvent.Type.ContextMenu,
    }
)


class SplitPane(QObject):
    """Keeps the pane of a split window in step with the window's main canvas."""

    def __init__(self, main: WriterCanvasView, pane: WriterCanvasView) -> None:
        super().__init__(pane)
        self.main = main
        self.pane = pane
        self._mirroring = False
        self._state: dict[str, Any] = {}
        link_canvases(main, pane)
        pane.set_view_mode(main.view_mode)
        pane.set_zoom(main.zoom)
        pane.show_text_caret(main.text_caret())
        self.sync_state()

        self._links: list[tuple[Any, Any]] = []
        for source, target in ((main, pane), (pane, main)):

            def mirror(s: Any = source, t: Any = target) -> None:
                self._mirror_caret(s, t)

            self._connect(source.controller.caret_changed, mirror)
            self._connect(source.controller.selection_changed, mirror)
            self._connect(source.zoom_changed, target.set_zoom)
        self._connect(main.view_mode_changed, pane.set_view_mode)
        self._connect(main.table_tool_changed, self._follow_table_tool)
        self._connect(pane.table_tool_changed, self._lead_table_tool)
        for name in ("float_selected", "header_footer_requested", "equation_edit_requested"):
            self._connect(getattr(pane, name), lambda arg, n=name: self._relay(n, arg))
        self._watched = (main, main.viewport(), pane, pane.viewport())
        for widget in self._watched:
            widget.installEventFilter(self)

    def _connect(self, signal: Any, slot: Any) -> None:
        signal.connect(slot)
        self._links.append((signal, slot))

    def close(self) -> None:
        """Stop mirroring and let go of the document."""
        self.sync_state()
        for signal, slot in self._links:
            signal.disconnect(slot)
        self._links = []
        for widget in self._watched:
            widget.removeEventFilter(self)
        if self.pane.link is not None:
            self.pane.link.leave(self.pane)

    # -- caret and options ---------------------------------------------------------

    def _mirror_caret(self, source: Any, target: Any) -> None:
        if self._mirroring or source.text_caret() == target.text_caret():
            return
        self._mirroring = True
        try:
            target.show_text_caret(source.text_caret())
        finally:
            self._mirroring = False

    def sync_state(self) -> None:
        """Take over what changed on either side since the last call (the pane's first)."""
        for owner, names in (("", _CANVAS_STATE), ("controller", _CONTROLLER_STATE)):
            main = getattr(self.main, owner) if owner else self.main
            pane = getattr(self.pane, owner) if owner else self.pane
            for name in names:
                ours, theirs = getattr(main, name, None), getattr(pane, name, None)
                if ours is theirs:
                    self._state[name] = ours
                    continue
                pane_led = name in self._state and theirs is not self._state[name]
                value = theirs if pane_led else ours
                setattr(main if pane_led else pane, name, value)
                self._state[name] = value
                (self.main if pane_led else self.pane).viewport().update()

    def _relay(self, name: str, arg: Any) -> None:
        self.sync_state()
        getattr(self.main, name).emit(arg)

    def _follow_table_tool(self, kind: Any) -> None:
        if self.pane.table_tool != kind:
            self.pane.set_table_tool(kind)

    def _lead_table_tool(self, kind: Any) -> None:
        if self.main.table_tool != kind:
            self.main.set_table_tool(kind)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in _SYNC_EVENTS:
            self.sync_state()
        return False
