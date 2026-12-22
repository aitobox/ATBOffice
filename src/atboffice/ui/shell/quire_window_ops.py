# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View > Window > New Window for Quire (#789).

New Window opens a second window on the same document, as Word does: both show and edit
one document with one undo history, and their titles read ``Letter.docx:1`` and
``Letter.docx:2``. Closing one of them does not ask to save while another still shows
the document, and saving in one marks it saved in all.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect

from atboffice.modules.writer.views.linked_canvases import link_canvases

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

#: What a window knows about its document besides the document itself.
_DOCUMENT_STATE = (
    "current_file_path",
    "active_template",
    "_package_password",
    "_doc_props",
    "_document_metadata",
)


def window_group(window: Any) -> list[Any]:
    """The open windows that show ``window``'s document, in the order they opened."""
    view = getattr(window, "writer_view", None)
    link = view.canvas_view.link if view is not None else None
    group: list[Any] = []
    for canvas in link.canvases if link is not None else ():
        owner = canvas.window()
        if hasattr(owner, "writer_view") and owner not in group:
            group.append(owner)
    return group if window in group else [window]


def other_windows(window: Any) -> list[Any]:
    return [w for w in window_group(window) if w is not window]


def window_number(window: Any) -> int | None:
    """``n`` of the ``:n`` title suffix, or None when one window shows the document."""
    group = window_group(window)
    return group.index(window) + 1 if len(group) > 1 else None


def new_window(window: QuireWindow) -> QuireWindow:
    """View > New Window: a second window on the same document."""
    from atboffice.core.window_manager import WindowManager
    from atboffice.ui.shell.quire_window import QuireWindow

    other = QuireWindow(file_path=None)
    other.set_theme(window.current_theme, style=window.current_style)
    canvas, other_canvas = window.writer_view.canvas_view, other.writer_view.canvas_view
    link = link_canvases(canvas, other_canvas)
    if _on_membership not in link.listeners:
        link.listeners.append(_on_membership)
    other.writer_view.mailmerge_engine = window.writer_view.mailmerge_engine
    _on_membership(other_canvas)
    share_document_state(window)
    WindowManager.get_instance().register_window(other)
    geo = window.geometry()
    other.setGeometry(QRect(geo.left() + 24, geo.top() + 24, geo.width(), geo.height()))
    other.show()
    other_canvas.set_zoom(canvas.zoom)
    other_canvas.show_text_caret(canvas.text_caret())
    other_canvas.scroll_to_caret()
    other.raise_()
    other.activateWindow()
    return other


def share_document_state(window: Any) -> None:
    """Give the other windows on the document ``window``'s path, password and saved state."""
    state = {name: getattr(window, name) for name in _DOCUMENT_STATE}
    for other in other_windows(window):
        changed = [name for name, value in state.items() if getattr(other, name) is not value]
        for name in changed:
            setattr(other, name, state[name])
        if other.is_modified != window.is_modified:
            other.show_modified(window.is_modified)
        elif changed:
            other.update_window_title()


def leave_document(window: Any) -> None:
    """Take ``window`` off its document, which the other windows on it keep."""
    canvas = window.writer_view.canvas_view
    if canvas.link is not None:
        window.writer_view.set_split(False)
        canvas.link.leave(canvas)


def _on_membership(canvas: Any) -> None:
    """A canvas joined or left: renumber the windows and follow the right undo history."""
    windows = [canvas.window()]
    link = canvas.link or (canvas.left_links[-1] if canvas.left_links else None)
    if link is not None:
        windows += [c.window() for c in link.canvases]
    for window in dict.fromkeys(windows):
        if hasattr(window, "writer_view") and not window._is_closed:
            window.bind_undo_service()
            window.update_window_title()
