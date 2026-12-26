# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ready-to-paste settings that connect an MCP client to this ATBOffice.

The command always names this very installation, so a client started from
anywhere finds it. By default it is ``--mcp``, which works on the documents on
screen when the desktop application allows it and on files otherwise; with
``headless`` it never touches the desktop application.
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

#: The name the server gets in a client's settings.
SERVER_KEY = "atboffice"

CLAUDE_DESKTOP = "claude-desktop"
CURSOR = "cursor"
ANTIGRAVITY = "antigravity"
CLAUDE_CODE = "claude-code"
GENERIC_HTTP = "http"

#: Clients, in the order a person is offered them. The names are product names.
CLIENTS: tuple[tuple[str, str], ...] = (
    (CLAUDE_DESKTOP, "Claude Desktop"),
    (CURSOR, "Cursor"),
    (ANTIGRAVITY, "Antigravity"),
    (CLAUDE_CODE, "Claude Code"),
    (GENERIC_HTTP, "Streamable HTTP"),
)


@dataclass(frozen=True)
class LaunchCommand:
    """How a client starts ATBOffice as an MCP server."""

    program: str
    arguments: tuple[str, ...]
    environment: dict[str, str] = field(default_factory=dict)

    @property
    def line(self) -> list[str]:
        """Program and arguments together."""
        return [self.program, *self.arguments]

    def shell(self) -> str:
        """The command as it is typed in a terminal of this platform."""
        if sys.platform == "win32":
            return subprocess.list2cmdline(self.line)
        return shlex.join(self.line)


def is_packaged() -> bool:
    """Whether this is a built application rather than a Python environment."""
    main_module = sys.modules.get("__main__")
    return bool(
        getattr(sys, "frozen", False)
        or os.environ.get("NUITKA_ONEFILE_BINARY")
        or (main_module is not None and hasattr(main_module, "__compiled__"))
    )


def _packaged_program() -> str:
    """The built application's own program file.

    Not ``sys.executable``: Nuitka names a ``python`` there that a standalone
    build does not contain.
    """
    compiled = getattr(sys.modules.get("__main__"), "__compiled__", None)
    candidates = (
        os.environ.get("NUITKA_ONEFILE_BINARY"),
        getattr(compiled, "process_exe", None),
        sys.argv[0] if sys.argv else None,
        sys.executable,
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return str(Path(candidate).absolute())
    return sys.executable


def launch_command(*, headless: bool = False) -> LaunchCommand:
    """The command that starts this installation as an MCP server."""
    mode = ("--headless",) if headless else ()
    if is_packaged():
        # An AppImage runs from a mount that is gone when it exits.
        image = os.environ.get("APPIMAGE", "").strip()
        if image:
            return LaunchCommand(image, ("--mcp", *mode))
        return LaunchCommand(_packaged_program(), ("--mcp", *mode))

    environment = {}
    try:
        importlib.metadata.version("atboffice")
    except importlib.metadata.PackageNotFoundError:
        # A checkout that was never installed: tell Python where it is.
        environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
    return LaunchCommand(sys.executable, ("-m", "atboffice", "--mcp", *mode), environment)


def config_location(client: str) -> str:
    """The settings file a client's configuration goes into, empty when there is none."""
    if client == CLAUDE_DESKTOP:
        if sys.platform == "win32":
            return r"%APPDATA%\Claude\claude_desktop_config.json"
        if sys.platform == "darwin":
            return "~/Library/Application Support/Claude/claude_desktop_config.json"
        return "~/.config/Claude/claude_desktop_config.json"
    return {
        CURSOR: "~/.cursor/mcp.json",
        ANTIGRAVITY: "~/.gemini/antigravity/mcp_config.json",
    }.get(client, "")


def client_config(client: str, *, headless: bool = False, url: str = "", token: str = "") -> str:
    """What to paste for ``client``.

    ``url`` and ``token`` are the running in-app server's, for a client that
    connects to it directly; the token is new each time the server starts.
    """
    if client == GENERIC_HTTP:
        return _json(
            {
                "mcpServers": {
                    SERVER_KEY: {
                        "type": "http",
                        "url": url,
                        "headers": {"Authorization": f"Bearer {token}"},
                    }
                }
            }
        )
    command = launch_command(headless=headless)
    if client == CLAUDE_CODE:
        variables = "".join(
            f"-e {shlex.quote(f'{name}={value}')} " for name, value in command.environment.items()
        )
        # Options come before the name, and -e takes values until the next option.
        return f"claude mcp add {variables}--scope user {SERVER_KEY} -- {command.shell()}"
    entry: dict[str, object] = {"command": command.program, "args": list(command.arguments)}
    if command.environment:
        entry["env"] = command.environment
    return _json({"mcpServers": {SERVER_KEY: entry}})


def _json(value: object) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False)


__all__ = [
    "ANTIGRAVITY",
    "CLAUDE_CODE",
    "CLAUDE_DESKTOP",
    "CLIENTS",
    "CURSOR",
    "GENERIC_HTTP",
    "LaunchCommand",
    "client_config",
    "config_location",
    "is_packaged",
    "launch_command",
]
