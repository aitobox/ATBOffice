# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The in-app MCP server, as the windows, the console and Options see it.

One object holds the person's three choices (start with the application, the
port, open documents only) and starts and stops the server. Everything that
shows them listens to :attr:`McpController.changed`, so a choice made in one
place appears in the others at once.

The server and the calls it serves report from threads of their own. The
signals here carry those reports to the GUI thread.
"""

from __future__ import annotations

import logging
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from atboffice.core.settings import get_app_settings

logger = logging.getLogger(__name__)

ENABLED_KEY = "mcp/enable_local_server"
PORT_KEY = "mcp/port"
RESTRICT_KEY = "mcp/restrict_to_open_documents"


class McpController(QObject):
    """The person's switch for letting agents work in this application."""

    #: The server's state or one of the choices changed.
    changed = Signal()
    #: A tool call started or ended; carries its ``McpCallRecord``.
    call_reported = Signal(object)
    _reported = Signal()

    def __init__(self) -> None:
        super().__init__(QApplication.instance())
        from atboffice.mcp.server import get_local_server
        from atboffice.mcp.telemetry import get_call_history

        self._starting = False
        self._server = get_local_server()
        self._removers = [
            self._server.add_status_listener(lambda _status: self._reported.emit()),
            get_call_history().add_observer(self.call_reported.emit),
        ]
        self._reported.connect(self._on_reported)

    def _on_reported(self) -> None:
        status = self.status()
        if status.running or status.last_error:
            self._starting = False
        self.changed.emit()

    def close(self) -> None:
        """Stop listening to the server and the call history."""
        for remove in self._removers:
            remove()
        self._removers = []

    # -- state ---------------------------------------------------------------------

    @property
    def supported(self) -> bool:
        """Whether this build may listen at all; the Mac App Store one may not."""
        from atboffice.mcp.lifecycle import mcp_supported

        return mcp_supported()

    @property
    def starting(self) -> bool:
        """Whether a start was asked for and has not finished."""
        return self._starting

    def status(self) -> Any:
        """The server's ``LocalServerStatus``."""
        return self._server.status()

    @property
    def auto_start(self) -> bool:
        return bool(get_app_settings().get_value(ENABLED_KEY, False))

    @property
    def port(self) -> int:
        return int(get_app_settings().get_value(PORT_KEY, 7345))

    @property
    def restricted(self) -> bool:
        return bool(get_app_settings().get_value(RESTRICT_KEY, False))

    # -- choices -------------------------------------------------------------------

    def set_auto_start(self, enabled: bool) -> None:
        """Start the server with the application from now on, or not."""
        self._store(ENABLED_KEY, enabled)

    def set_port(self, port: int) -> None:
        """Listen on ``port`` from the next start."""
        self._store(PORT_KEY, port)

    def set_restricted(self, restricted: bool) -> None:
        """Let agents touch only open documents; takes effect at once."""
        self._server.set_restrict_to_open_documents(restricted)
        self._store(RESTRICT_KEY, restricted)

    def _store(self, key: str, value: Any) -> None:
        settings = get_app_settings()
        if settings.get_value(key) != value:
            settings.set_value(key, value)
            self.changed.emit()

    # -- the server -----------------------------------------------------------------

    def start(self) -> None:
        """Start listening; :attr:`changed` tells when it does, or why it cannot."""
        if not self.supported or self._starting or self.status().running:
            return
        from atboffice.mcp.lifecycle import start_in_background

        self._starting = True
        start_in_background(self.port, restrict=self.restricted)
        self.changed.emit()

    def stop(self) -> None:
        """Stop listening."""
        self._starting = False
        self._server.stop()

    def connection_text(self) -> str:
        """The endpoint and this run's token, for a client that connects directly."""
        status = self.status()
        return f"{status.url} Authorization: Bearer {status.token}" if status.running else ""


_controller: McpController | None = None


def mcp_controller() -> McpController:
    """The application's one controller, made on first use on the GUI thread."""
    global _controller
    from atboffice.mcp.server import get_local_server

    if _controller is not None and _controller._server is not get_local_server():
        _controller.close()  # The server was replaced, which only tests do.
        _controller = None
    if _controller is None:
        _controller = McpController()
    return _controller


def show_mcp_console() -> Any:
    """Open the MCP Console, or bring it to the front; returns the dialog."""
    from atboffice.ui.dialogs.mcp_console_dialog import McpConsoleDialog

    return McpConsoleDialog.show_console()


#: How long the status bar shows how a call ended.
RESULT_SHOWN_MS = 3000


def single_shot(parent: QObject, milliseconds: int) -> QTimer:
    """A restartable one-shot timer that ends with ``parent``."""
    timer = QTimer(parent)
    timer.setSingleShot(True)
    timer.setInterval(milliseconds)
    return timer
