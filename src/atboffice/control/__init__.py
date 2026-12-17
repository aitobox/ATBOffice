# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Control layer: document sessions, commands, and undo coordination.

The Control layer is what a UI action and an external agent both go through, so
an edit has exactly one implementation whether it came from a menu, a shortcut
or an MCP request. It owns:

* :mod:`atboffice.control.session` — :class:`DocumentSession` (one open
  document: its model, revision, history and observers) and
  :class:`SessionManager` (every open session, headless or window-attached).

Control code may use the Model layer and ``QtCore``, but never
``PySide6.QtWidgets``, ``atboffice.ui`` or an editor's views, dialogs or panes:
it has to run with no GUI at all. The architecture gate in
``tests/architecture/test_layer_boundaries.py`` enforces that.
"""

from __future__ import annotations

from atboffice.control.session import (
    ORIGIN_AGENT,
    ORIGIN_SCRIPT,
    ORIGIN_UI,
    ChangeEvent,
    DocumentSession,
    SessionManager,
    StaleRevisionError,
    get_session_manager,
    reset_session_manager,
)

__all__ = [
    "ORIGIN_AGENT",
    "ORIGIN_SCRIPT",
    "ORIGIN_UI",
    "ChangeEvent",
    "DocumentSession",
    "SessionManager",
    "StaleRevisionError",
    "get_session_manager",
    "reset_session_manager",
]
