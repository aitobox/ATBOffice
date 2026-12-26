# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``atboffice --mcp`` and ``atboffice-mcp``: the command an MCP client runs.

Both names lead to :func:`run_mcp_cli`, which serves documents over standard
input and output with no window. Standard output carries the protocol, so
everything else goes to standard error.
"""

from __future__ import annotations

import argparse
import logging
import os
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
    args = build_parser(prog).parse_args(argv)
    # stdout is the protocol stream: logging must never go there.
    logging.basicConfig(level=getattr(logging, args.log_level), stream=sys.stderr)
    return serve_headless(args.paths)


def serve_headless(paths: list[str]) -> int:
    """Serve documents from this process, with no window anywhere."""
    from atboffice.mcp.server import McpUnavailableError, build_server
    from atboffice.mcp.tools import ToolSurface

    surface = ToolSurface()
    try:
        server = build_server(surface)
    except McpUnavailableError as err:
        print(str(err), file=sys.stderr)
        return 2

    from atboffice.control.runtime import OFFSCREEN_PLATFORM, ensure_headless_application

    # Not a default: a desktop session's own platform would put this process,
    # which nobody is looking at, on the person's screen.
    os.environ["QT_QPA_PLATFORM"] = OFFSCREEN_PLATFORM
    # Kept until the server ends; Qt goes away with the last reference.
    application = ensure_headless_application([])

    for path in paths:
        opened = surface.open_document(path)
        if not opened.get("ok"):
            logger.warning("Could not open %s: %s", path, opened.get("error"))

    server.run("stdio")
    del application
    return 0
