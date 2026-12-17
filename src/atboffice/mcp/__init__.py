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
* :mod:`atboffice.mcp.windows` — ``show_document``, the one tool that needs the
  shell; importing it is what pulls the GUI in.

The ``mcp`` SDK is an optional dependency (``pip install "atboffice[mcp]"``), so
this package imports nothing from it at module level.
"""

from __future__ import annotations

from atboffice.mcp.tools import TOOL_NAMES, ToolSurface, describe_session

__all__ = ["TOOL_NAMES", "ToolSurface", "describe_session"]
