# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The process the tools work in: the desktop application, or one with no window.

The tools are the same in both. What differs is the thread they must run on and
what the person allows, and that is all a host decides.

Every tool call runs on the thread that owns Qt. Document models, undo stacks
and font metrics belong to it, while the MCP SDK calls a tool from whichever
worker thread is free.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Protocol, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

MODE_HEADLESS = "headless"
MODE_LIVE_GUI = "live_gui"


def _on_qt_thread() -> bool:
    """Whether this thread owns the Qt application (or there is none yet)."""
    from PySide6.QtCore import QCoreApplication, QThread

    app = QCoreApplication.instance()
    return app is None or QThread.currentThread() is app.thread()


class ToolHost:
    """A process of its own, with no window: ``atboffice --mcp --headless``."""

    mode = MODE_HEADLESS

    @property
    def restricted(self) -> bool:
        """Whether agents may only touch documents open in a window."""
        return False

    def run(self, call: Callable[[], T]) -> T:
        """Run ``call`` on the main thread, where the event loop and Qt live."""
        if _on_qt_thread():
            return call()
        from anyio import from_thread

        return from_thread.run_sync(call)

    def status(self) -> dict[str, Any]:
        """What ``get_runtime_status`` says about the server; never the token."""
        return {"running": True, "transport": "stdio", "url": ""}


class LocalServer(Protocol):
    """The part of :class:`~atboffice.mcp.server.LocalMcpServer` a host needs."""

    @property
    def restrict_to_open_documents(self) -> bool: ...

    def status(self) -> Any: ...


class LiveGuiHost(ToolHost):
    """The desktop application, with the person at the keyboard."""

    mode = MODE_LIVE_GUI

    def __init__(self, server: LocalServer) -> None:
        self._server = server

    @property
    def restricted(self) -> bool:
        """The person's choice, read afresh for every call."""
        return bool(self._server.restrict_to_open_documents)

    def run(self, call: Callable[[], T]) -> T:
        """Run ``call`` on the GUI thread, against the documents now on screen."""
        from atboffice.control.commands import run_on_gui_thread

        def on_gui_thread() -> T:
            from atboffice.mcp.windows import sync_window_sessions

            sync_window_sessions()
            return call()

        result: T = run_on_gui_thread(on_gui_thread)
        return result

    def status(self) -> dict[str, Any]:
        """The in-app server's state, without the token that opens it."""
        status = self._server.status()
        return {"running": status.running, "transport": "http", "url": status.url}


__all__ = ["MODE_HEADLESS", "MODE_LIVE_GUI", "LiveGuiHost", "ToolHost"]
