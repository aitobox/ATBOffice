# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``atboffice --mcp`` and ``atboffice-mcp``: the command an MCP client runs.

Both names lead to :func:`run_mcp_cli`. When the desktop application is running
with its in-app server on, the conversation is bridged to it, so the agent edits
what the person sees; otherwise, or with ``--headless``, this process works on
the files itself with no window. Standard output carries the protocol, so
everything else goes to standard error.
"""

from __future__ import annotations

import argparse
import logging
import sys

logger = logging.getLogger(__name__)

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def build_parser(prog: str) -> argparse.ArgumentParser:
    """The options ``--mcp`` accepts."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Serve ATBOffice documents to an MCP client over stdio.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Work on files in this process, whether or not ATBOffice is open.",
    )
    parser.add_argument(
        "--log-level",
        default="WARNING",
        choices=LOG_LEVELS,
        help="How much to log to stderr (stdout carries the protocol).",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        metavar="PATH",
        help="Documents to open before the client connects.",
    )
    return parser


def run_mcp_cli(argv: list[str] | None = None, *, prog: str = "atboffice --mcp") -> int:
    """Serve MCP over stdio until the client disconnects; returns the exit code."""
    if sys.stdin is None or sys.stdout is None:
        # Double-clicked on Windows, say: there is no client at the other end.
        logger.error("--mcp needs an MCP client on its standard input and output")
        return 2
    args = build_parser(prog).parse_args(argv)
    # stdout is the protocol stream: logging must never go there.
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        handlers=[logging.StreamHandler(sys.stderr) if sys.stderr else logging.NullHandler()],
    )
    if not args.headless:
        code = serve_through_desktop(args.paths)
        if code is not None:
            return code
    return serve_headless(args.paths)


def serve_through_desktop(paths: list[str]) -> int | None:
    """Bridge to the ATBOffice that is on screen; None when there is none to use.

    The choice is made once, when the client connects. After that a desktop
    application that goes away is an error the client hears about, never a
    reason to edit the same files from here.
    """
    from atboffice.mcp.bridge import BridgeUnavailableError, load_http_client, run_bridge
    from atboffice.mcp.discovery import find_live_server

    info = find_live_server()
    if info is None:
        logger.info("No running ATBOffice accepts agents; working on files directly")
        return None
    try:
        load_http_client()
    except BridgeUnavailableError as err:
        logger.warning("%s", err)
        return None
    logger.info("Connected to the running ATBOffice (process %s)", info.pid)
    return run_bridge(info, paths)


def serve_headless(paths: list[str]) -> int:
    """Serve documents from this process, with no window anywhere."""
    from atboffice.mcp.server import McpUnavailableError, build_server
    from atboffice.mcp.telemetry import TRANSPORT_HEADLESS, current_transport
    from atboffice.mcp.tools import ToolSurface

    current_transport.set(TRANSPORT_HEADLESS)
    surface = ToolSurface()
    try:
        server = build_server(surface)
    except McpUnavailableError as err:
        if sys.stderr is not None:
            print(str(err), file=sys.stderr)
        return 2

    from atboffice.control.runtime import ensure_widget_application

    # With widgets, although no window is ever shown: PDF and PNG exports are
    # painted by the editors' own views.
    ensure_widget_application()

    for path in paths:
        opened = surface.open_document(path)
        if not opened.get("ok"):
            logger.warning("Could not open %s: %s", path, opened["error"]["message"])

    server.run("stdio")
    return 0
