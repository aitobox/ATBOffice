# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""When the desktop application starts and stops its in-app MCP server.

Off until the person turns it on; from then on it comes back with the
application. The Mac App Store build has no permission to listen on a socket, so
it never starts one.
"""

from __future__ import annotations

import logging
import sys
import threading

logger = logging.getLogger(__name__)

_starting: threading.Thread | None = None


def mcp_supported() -> bool:
    """Whether this build may listen at all (the Mac App Store sandbox may not)."""
    from atboffice.core.distribution import is_mas_build

    return not is_mas_build()


def auto_start() -> bool:
    """Bring the server up in the background if the person enabled it.

    Loading the MCP SDK takes a moment, so it happens off the GUI thread and the
    first window is not held up. A port that is taken is reported through the
    server's status, not raised. Returns whether a start was attempted.
    """
    from atboffice.core.settings import get_app_settings

    # Cheap check first: an installation that never enabled MCP loads nothing.
    settings = get_app_settings()
    if not settings.get_value("mcp/enable_local_server", False):
        return False
    if not mcp_supported():
        logger.info("The Mac App Store build does not run the in-app MCP server")
        return False

    start_in_background(
        int(settings.get_value("mcp/port", 7345)),
        restrict=bool(settings.get_value("mcp/restrict_to_open_documents", False)),
    )
    return True


def start_in_background(port: int, *, restrict: bool) -> None:
    """Start the server on ``port`` without holding up the GUI thread, which calls this.

    Whoever watches the server's status hears how it went; a missing SDK is
    reported there too.
    """
    global _starting
    from atboffice.control.commands import get_command_bus
    from atboffice.mcp.server import get_local_server, mcp_available

    # The commands load Qt-side modules; do that here, on the GUI thread, so the
    # server's thread only ever finds them ready.
    get_command_bus()
    server = get_local_server(port=port)
    server.set_restrict_to_open_documents(restrict)

    def run() -> None:
        try:
            if mcp_available():
                server.start()
            else:
                server.report_problem('pip install "atboffice[mcp]"')
        except Exception as err:
            logger.exception("Could not start the in-app MCP server")
            server.report_problem(str(err) or type(err).__name__)

    _starting = threading.Thread(target=run, name="atboffice-mcp-start", daemon=True)
    _starting.start()


def shut_down() -> None:
    """Stop the server as the application quits, discovery file included."""
    global _starting
    starting, _starting = _starting, None
    if starting is not None and starting.is_alive():
        starting.join(timeout=10)

    server_module = sys.modules.get("atboffice.mcp.server")
    if server_module is None:
        return  # Nobody asked for the server in this run.
    server = server_module.current_local_server()
    if server is not None:
        server.stop()
