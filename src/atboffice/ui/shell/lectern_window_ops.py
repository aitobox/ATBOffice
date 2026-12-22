# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View > New Window for Lectern: several windows on one deck (#806).

The windows show one :class:`Presentation` and share one
:class:`~atboffice.ui.shell.lectern_history.PresentationHistory`, which knows them all:
an edit or an undo in one is redrawn in the others. Their titles read ``Deck.pptx:1``
and ``Deck.pptx:2``. A window that closes or opens another file leaves the group.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow

#: Window state that belongs to the deck, so every window showing it has the same.
_DOCUMENT_STATE = (
    "current_file_path",
    "active_template",
    "_package_password",
    "_doc_props",
    "_document_metadata",
)


def window_group(window: Any) -> list[Any]:
    """The open windows that show ``window``'s deck, in the order they opened."""
    history = getattr(window, "history", None)
    windows = list(history.windows) if history is not None else []
    return windows if window in windows else [window]


def other_windows(window: Any) -> list[Any]:
    return [w for w in window_group(window) if w is not window]


def window_number(window: Any) -> int | None:
    """``n`` of the ``:n`` title suffix, or None when one window shows the deck."""
    group = window_group(window)
    return group.index(window) + 1 if len(group) > 1 else None


def _use_history(window: Any, history: Any) -> None:
    """Make ``history`` the undo history of ``window`` and of its document session."""
    window.history = history
    window.bind_undo_service()
    session = getattr(window, "_session", None)
    if session is not None and not session.closed:
        session.history = history.service
        session.bind_view(history)


def new_window(window: LecternWindow) -> LecternWindow:
    """View > New Window: a second window on the same deck."""
    from atboffice.core.window_manager import WindowManager
    from atboffice.ui.shell.lectern_window import LecternWindow

    window.flush_pending_edits()
    other = LecternWindow(file_path=None)
    other.set_theme(window.current_theme, style=window.current_style)
    slide = window.presentation_view.workspace.current_slide_index
    # The deck first: loading it into the new window must not reset the shared history.
    other.presentation_view.load_presentation(window.presentation)
    other.history.cancel_pending()
    window.history.join(other)
    _use_history(other, window.history)
    other.presentation_view.workspace.set_current_slide_index(slide)
    share_document_state(window)
    WindowManager.get_instance().register_window(other)
    geo = window.geometry()
    other.setGeometry(QRect(geo.left() + 24, geo.top() + 24, geo.width(), geo.height()))
    other.show()
    other.raise_()
    other.activateWindow()
    for member in window_group(window):
        member.update_window_title()
    return other


def share_document_state(window: Any) -> None:
    """Give the other windows on the deck ``window``'s path, password and saved state."""
    for other in other_windows(window):
        for name in _DOCUMENT_STATE:
            if hasattr(window, name):
                setattr(other, name, getattr(window, name))
        if other.is_modified != window.is_modified:
            other.show_modified(window.is_modified)
        else:
            other.update_window_title()


def leave_deck(window: Any) -> None:
    """Take ``window`` off its deck, which the other windows on it keep."""
    from atboffice.ui.shell.lectern_history import PresentationHistory

    others = other_windows(window)
    if not others:
        return
    window.history.leave(window)
    _use_history(window, PresentationHistory(window))
    for other in others:
        other.update_window_title()


def on_presentation_loaded(window: Any) -> None:
    """A deck was loaded into ``window``: start its history, in its own group."""
    history = window.history
    if history.recorder.restoring:
        return
    if other_windows(window) and window.presentation is not history.recorder.source:
        leave_deck(window)
        return
    history.reset()


__all__ = [
    "leave_deck",
    "new_window",
    "on_presentation_loaded",
    "other_windows",
    "share_document_state",
    "window_group",
    "window_number",
]
