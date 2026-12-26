# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Model Context Protocol server: ATBOffice documents, open to an agent.

An agent works through the same Control-layer commands a menu item does, so
there is no second implementation of an edit to keep in step, and the person
can undo an agent's work with ``Ctrl+Z`` like any other change.

The surface is generic on purpose. One MCP tool per editor command would put
hundreds of schemas into an agent's context window; instead an agent calls
``list_commands`` and ``describe_command`` to find out what a document supports.

* :mod:`atboffice.mcp.tools` — the tools, as plain Python. No ``mcp`` SDK
  needed, so the suite's own tests cover them.
* :mod:`atboffice.mcp.server` — the stdio server behind ``atboffice-mcp`` and
  the opt-in in-app one, which binds ``127.0.0.1`` with a per-run bearer token
  and is off until the person turns it on.
* :mod:`atboffice.mcp.cli` — ``atboffice --mcp``, the command an MCP client runs.
* :mod:`atboffice.mcp.bridge` — carrying that client's conversation to the
  ATBOffice that is on screen.
* :mod:`atboffice.mcp.discovery` — the file that tells it where a running
  desktop application listens.
* :mod:`atboffice.mcp.lifecycle` — starting the in-app server with the
  application, and stopping it on quit.
* :mod:`atboffice.mcp.client_config` and :mod:`atboffice.mcp.self_test` — what a
  person pastes into their client, and a check that it works.
* :mod:`atboffice.mcp.host` and :mod:`atboffice.mcp.policy` — the thread a tool
  runs on, and what it may do to files.
* :mod:`atboffice.mcp.telemetry` — the record of every call, credentials removed.
* :mod:`atboffice.mcp.windows` — ``show_document``, the one tool that needs the
  shell; importing it is what pulls the GUI in.

The ``mcp`` SDK is an optional dependency (``pip install "atboffice[mcp]"``), so
this package imports nothing from it at module level.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from atboffice.mcp.tools import TOOL_NAMES, ToolSurface, describe_session

__all__ = ["TOOL_NAMES", "ToolSurface", "describe_session"]


def __getattr__(name: str) -> Any:
    """Load the tools on first use: they need Qt, and the stdio bridge must not."""
    if name in __all__:
        from atboffice.mcp import tools

        return getattr(tools, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
