# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Attaching a GUI window to a session an agent already has open.

This is the one place in ``atboffice/mcp/`` that reaches into the shell, which
is why it is a module of its own: everything else in the MCP package works with
no GUI at all, and importing this module is what pulls the shell in.

``show_document`` is the bridge between the two halves of the design. An agent
opens a file headlessly, edits it, and then asks for a window; the window binds
to the *same* :class:`~atboffice.control.session.DocumentSession`, so from that
moment the person sees every agent edit, and the agent sees the person's.
"""

from __future__ import annotations

import logging
from typing import Any

from atboffice.control.runtime import is_offscreen
from atboffice.control.session import DocumentSession

logger = logging.getLogger(__name__)

#: Document kind to the editor that shows it, as the shell names them.
APP_TYPE_BY_KIND: dict[str, str] = {
    "writer": "quire",
    "spreadsheet": "ledger",
    "presentation": "lectern",
}


def gui_is_available() -> bool:
    """Whether this process can create windows at all.

    A ``QGuiApplication`` (which the headless runtime makes) cannot hold
    widgets; only a ``QApplication`` can. One on the ``offscreen`` platform can,
    but nobody would see the window, so that counts as headless too.
    """
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:  # pragma: no cover - PySide6 is a hard dependency
        return False
    return QApplication.instance() is not None and not is_offscreen()


def attach_window_to_session(session: DocumentSession) -> bool:
    """Show ``session`` in a window, creating one if the session has none.

    Returns:
        True when a window was created, False when the session already had one.

    Raises:
        RuntimeError: This process has no widget application, so no window can
            exist; or the document kind has no editor.
    """
    if session.has_window:
        return False
    if not gui_is_available():
        raise RuntimeError(
            "This process is running headless, so no window can be shown; "
            "start the suite's GUI and enable the in-app MCP server instead"
        )

    app_type = APP_TYPE_BY_KIND.get(session.kind)
    if app_type is None:
        raise RuntimeError(f"No editor shows {session.kind!r} documents")

    from atboffice.control.commands import run_on_gui_thread

    return bool(run_on_gui_thread(lambda: _open_window(session, app_type)))


def _open_window(session: DocumentSession, app_type: str) -> bool:
    """Create the window; widgets may only be made on the GUI thread."""
    from atboffice.core.window_manager import WindowManager

    manager = WindowManager.get_instance()
    window = manager.open_session_window(session, app_type)
    return window is not None


def sync_window_sessions() -> None:
    """Give every document on screen a session that matches its window.

    A window makes its session when the first command runs, so a document the
    person has only been typing in would otherwise be missing from the list an
    agent sees, and opening it would read a second copy from disk. A window that
    has since opened another file brings its session up to date the same way.
    Call this on the GUI thread.
    """
    from atboffice.core.window_manager import WindowManager

    for window in WindowManager.get_instance().active_windows:
        try:
            window.ensure_session()
        except Exception:
            logger.exception("Could not prepare %s for an agent", window)


def detach_window(session: DocumentSession, window: Any | None = None) -> None:
    """Stop showing ``session`` in its window; the session stays open."""
    session.detach_window(window)
