# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""MCP transports: the ``atboffice-mcp`` stdio server and the opt-in in-app one.

The tools themselves live in :mod:`atboffice.mcp.tools`; this module only wires
them to a transport, so the suite's tests exercise every tool whether or not the
optional ``mcp`` SDK is installed.

Two transports:

* **stdio** (``atboffice-mcp``) — a headless CLI agent runs the suite as a
  subprocess and talks over its standard streams. Nothing is listening on a
  socket, so nothing else on the machine can reach it.
* **in-app localhost** — off by default. When the person turns it on in Options
  the suite binds ``127.0.0.1`` only, with a bearer token generated for that
  run, and the status bar shows that an agent is connected. An agent then edits
  the documents already open on screen.
"""

from __future__ import annotations

import logging
import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from atboffice.mcp.tools import ToolSurface

logger = logging.getLogger(__name__)

#: Name the server reports to a client.
SERVER_NAME = "atboffice"

#: The in-app server binds this address and no other.
LOCALHOST = "127.0.0.1"

#: Default port for the in-app server; 0 asks the OS for a free one.
DEFAULT_PORT = 7345


class McpUnavailableError(RuntimeError):
    """The optional ``mcp`` SDK is not installed."""

    def __init__(self) -> None:
        super().__init__(
            "The MCP server needs the optional 'mcp' dependency; "
            'install it with `pip install "atboffice[mcp]"`.'
        )


def mcp_available() -> bool:
    """Whether the optional ``mcp`` SDK can be imported."""
    try:
        _load_server_class()
    except Exception:
        return False
    return True


def _load_server_class() -> Any:
    """The SDK's server class, across the 1.x and 2.x APIs.

    ``FastMCP`` was renamed ``MCPServer`` in mcp 2.0; both expose the
    ``.tool()`` decorator and ``run_stdio_async()`` this module uses.
    """
    try:
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:
        logger.debug("mcp.server.mcpserver is absent; trying the 1.x FastMCP module")
    try:
        # mcp 1.x; the installed SDK may be 2.x, where this module is a stub.
        from mcp.server.fastmcp import FastMCP  # type: ignore[attr-defined]

        return FastMCP
    except (ImportError, ModuleNotFoundError) as err:
        raise McpUnavailableError() from err


@dataclass
class ToolDefinition:
    """One generic tool, as it is advertised to an agent.

    Kept as data so the tool list can be asserted in a test without the SDK,
    and so both transports advertise exactly the same set.
    """

    name: str
    summary: str
    call: Callable[..., dict[str, Any]]


def tool_definitions(surface: ToolSurface) -> list[ToolDefinition]:
    """Every generic tool, bound to ``surface``."""
    return [
        ToolDefinition(
            "list_sessions",
            "List the documents ATBOffice has open, headless or on screen.",
            surface.list_sessions,
        ),
        ToolDefinition(
            "open_document",
            "Open a document from disk. A file already open on screen returns "
            "that window's session, so edits appear live.",
            surface.open_document,
        ),
        ToolDefinition(
            "show_document",
            "Show an open document in a window, so the person can watch and edit alongside you.",
            surface.show_document,
        ),
        ToolDefinition(
            "save_document",
            "Write an open document to disk, optionally to a new path.",
            surface.save_document,
        ),
        ToolDefinition(
            "close_document",
            "Close an open document. Unsaved changes are kept unless you pass discard=true.",
            surface.close_document,
        ),
        ToolDefinition(
            "list_commands",
            "List the commands a document supports. Pass session_id to get "
            "only the ones that apply to it.",
            surface.list_commands,
        ),
        ToolDefinition(
            "describe_command",
            "Get a command's description and the JSON Schema of its parameters.",
            surface.describe_command,
        ),
        ToolDefinition(
            "execute_command",
            "Run a command against a document. Pass expected_revision, the "
            "revision you last read, to be told rather than overwrite someone "
            "else's edit.",
            surface.execute_command,
        ),
        ToolDefinition("undo", "Undo steps in a document's history.", surface.undo),
        ToolDefinition("redo", "Redo steps in a document's history.", surface.redo),
        ToolDefinition(
            "history",
            "List what a document can undo and redo, newest first.",
            surface.history,
        ),
    ]


def build_server(surface: ToolSurface | None = None, *, name: str = SERVER_NAME) -> Any:
    """Build an MCP server exposing the generic tools.

    Raises:
        McpUnavailableError: The optional ``mcp`` SDK is not installed.
    """
    from atboffice import __version__ as atboffice_version

    server_class = _load_server_class()
    tools = ToolSurface() if surface is None else surface
    try:
        server = server_class(
            name=name,
            version=atboffice_version,
            instructions=(
                "ATBOffice exposes a small generic tool surface instead of one tool "
                "per editor command. Call list_commands for a document, then "
                "describe_command for the schema, then execute_command. Pass "
                "expected_revision so a concurrent edit by the person is reported "
                "rather than overwritten."
            ),
        )
    except TypeError:
        # mcp 1.x FastMCP takes a positional name and no version.
        server = server_class(name)

    for definition in tool_definitions(tools):
        _register_tool(server, definition)
    return server


def _register_tool(server: Any, definition: ToolDefinition) -> None:
    """Attach one tool to ``server``, keeping its name and docstring."""
    call = definition.call

    def run(**kwargs: Any) -> dict[str, Any]:
        try:
            return call(**kwargs)
        except TypeError as err:
            # A wrong argument name is the agent's mistake, not a crash.
            return {
                "ok": False,
                "error": {"code": "invalid_params", "message": str(err)},
            }
        except Exception as err:
            logger.exception("MCP tool %s failed", definition.name)
            return {
                "ok": False,
                "error": {"code": "failed", "message": str(err) or type(err).__name__},
            }

    run.__name__ = definition.name
    run.__doc__ = definition.summary
    # Agents read the real signature, so hand the SDK the bound tool's own.
    run.__signature__ = _public_signature(call)  # type: ignore[attr-defined]
    server.add_tool(run, name=definition.name, description=definition.summary)


def _public_signature(call: Callable[..., Any]) -> Any:
    """``call``'s signature without ``self``, for the SDK's schema generation."""
    import inspect

    signature = inspect.signature(call)
    return signature.replace(
        parameters=[p for p in signature.parameters.values() if p.name != "self"]
    )


# -- stdio transport ----------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    """Entry point for the ``atboffice-mcp`` console script."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="atboffice-mcp",
        description="Serve ATBOffice documents to an MCP client over stdio.",
    )
    parser.add_argument(
        "--log-level",
        default="WARNING",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="How much to log to stderr (stdout carries the protocol).",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="Documents to open before the client connects.",
    )
    args = parser.parse_args(argv)

    # stdout is the protocol stream: logging must never go there.
    logging.basicConfig(level=getattr(logging, args.log_level), stream=__import__("sys").stderr)

    try:
        server = build_server()
    except McpUnavailableError as err:
        print(str(err), file=__import__("sys").stderr)
        return 2

    from atboffice.control.runtime import ensure_headless_application

    ensure_headless_application([])

    surface = ToolSurface()
    for path in args.paths:
        opened = surface.open_document(path)
        if not opened.get("ok"):
            logger.warning("Could not open %s: %s", path, opened.get("error"))

    server.run("stdio")
    return 0


# -- in-app localhost transport -------------------------------------------------


@dataclass
class LocalServerStatus:
    """What the status bar and the Options dialog show about the in-app server.

    Attributes:
        running: Whether the server is listening.
        host: Always ``127.0.0.1`` when running.
        port: The port it listens on.
        token: The bearer token generated for this run. The person copies it
            into their agent; it is never written to disk.
        agents_connected: How many agents are connected right now.
    """

    running: bool = False
    host: str = ""
    port: int = 0
    token: str = ""
    agents_connected: int = 0

    @property
    def url(self) -> str:
        """The endpoint an agent connects to, empty while not running."""
        return f"http://{self.host}:{self.port}/mcp" if self.running else ""


class LocalMcpServer:
    """The opt-in in-app server: ``127.0.0.1`` only, bearer token, off by default.

    An unauthenticated local endpoint would let any process on the machine edit
    the person's open documents, so three things are deliberate: it never
    starts on its own, it binds only the loopback address, and every request
    must carry the token generated when it started.
    """

    def __init__(
        self,
        surface: ToolSurface | None = None,
        *,
        host: str = LOCALHOST,
        port: int = DEFAULT_PORT,
    ) -> None:
        if host != LOCALHOST:
            raise ValueError(f"The in-app MCP server binds {LOCALHOST} only, not {host!r}")
        self.host = host
        self.port = port
        self._surface = surface
        self._token = ""
        self._thread: threading.Thread | None = None
        self._uvicorn: Any = None
        self._lock = threading.RLock()
        self._agents = 0
        self._listeners: list[Callable[[LocalServerStatus], None]] = []

    # -- status ---------------------------------------------------------------

    @property
    def running(self) -> bool:
        """Whether the server is listening."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    @property
    def token(self) -> str:
        """The bearer token for this run."""
        return self._token

    def status(self) -> LocalServerStatus:
        """A snapshot for the UI."""
        return LocalServerStatus(
            running=self.running,
            host=self.host if self.running else "",
            port=self.port if self.running else 0,
            token=self._token,
            agents_connected=self._agents,
        )

    def add_status_listener(
        self, listener: Callable[[LocalServerStatus], None]
    ) -> Callable[[], None]:
        """Watch the server's status; returns a callable that stops watching."""
        self._listeners.append(listener)

        def remove() -> None:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass  # Already removed.

        return remove

    def _notify(self) -> None:
        status = self.status()
        for listener in list(self._listeners):
            try:
                listener(status)
            except Exception:
                logger.exception("MCP status listener failed")

    def agent_connected(self) -> None:
        """An agent opened a connection; the status bar says so."""
        with self._lock:
            self._agents += 1
        self._notify()

    def agent_disconnected(self) -> None:
        """An agent's connection closed."""
        with self._lock:
            self._agents = max(0, self._agents - 1)
        self._notify()

    # -- lifecycle -------------------------------------------------------------

    def start(self) -> LocalServerStatus:
        """Start listening and return the status, token included.

        Raises:
            McpUnavailableError: The optional ``mcp`` SDK is not installed.
        """
        with self._lock:
            if self.running:
                return self.status()
            app = self._build_app()
            self._token = secrets.token_urlsafe(32)
            self._thread = threading.Thread(
                target=self._serve, args=(app,), name="atboffice-mcp", daemon=True
            )
            self._thread.start()
        self._notify()
        return self.status()

    def stop(self) -> None:
        """Stop listening and forget the token."""
        with self._lock:
            server = self._uvicorn
            thread = self._thread
            self._uvicorn = None
            self._thread = None
            self._token = ""
            self._agents = 0
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=5)
        self._notify()

    def _build_app(self) -> Any:
        """The ASGI app, wrapped so every request must carry the token."""
        server = build_server(self._surface)
        app = server.streamable_http_app()
        return TokenGuard(app, self)

    def _serve(self, app: Any) -> None:
        """Run uvicorn until :meth:`stop` asks it to exit."""
        try:
            import uvicorn
        except ImportError:
            logger.exception("The in-app MCP server needs uvicorn")
            return
        config = uvicorn.Config(
            app, host=self.host, port=self.port, log_level="warning", lifespan="on"
        )
        instance = uvicorn.Server(config)
        self._uvicorn = instance
        try:
            instance.run()
        except Exception:
            logger.exception("The in-app MCP server stopped unexpectedly")


class TokenGuard:
    """ASGI middleware: refuse anything without the server's bearer token.

    Also counts connections, so the window can show that an agent is editing.
    """

    def __init__(self, app: Any, server: LocalMcpServer) -> None:
        self.app = app
        self.server = server

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        """Check the token, then hand over to the MCP app.

        Only the ASGI lifespan passes unchecked: it carries no request from
        anyone. Every other kind of connection must present the token, and one
        this middleware does not know how to refuse is dropped rather than
        waved through.
        """
        kind = scope.get("type")
        if kind == "lifespan":
            await self.app(scope, receive, send)
            return
        if kind not in ("http", "websocket"):
            logger.warning("Refusing an MCP connection of unknown kind %r", kind)
            return
        if not self._authorised(scope):
            if kind == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                await self._refuse(send)
            return
        self.server.agent_connected()
        try:
            await self.app(scope, receive, send)
        finally:
            self.server.agent_disconnected()

    def _authorised(self, scope: Any) -> bool:
        """Whether the request carries this run's token."""
        expected = self.server.token
        if not expected:
            return False
        for name, value in scope.get("headers") or ():
            if name.lower() != b"authorization":
                continue
            supplied = value.decode("latin-1", errors="replace").strip()
            prefix, _, raw = supplied.partition(" ")
            if prefix.lower() != "bearer":
                continue
            return secrets.compare_digest(raw.strip(), expected)
        return False

    @staticmethod
    async def _refuse(send: Any) -> None:
        """Answer 401 without saying anything about the token."""
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"www-authenticate", b"Bearer"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})


_local_server: LocalMcpServer | None = None


def get_local_server(*, port: int | None = None) -> LocalMcpServer:
    """The process's in-app server. Created stopped; it never starts on its own.

    ``port`` sets the port of a server that does not exist yet, and moves a
    stopped one; a running server keeps the port it is listening on, so stop it
    before moving it.
    """
    global _local_server
    if _local_server is None:
        _local_server = LocalMcpServer(port=port if port is not None else DEFAULT_PORT)
    elif port is not None and port != _local_server.port and not _local_server.running:
        _local_server.port = port
    return _local_server


def reset_local_server() -> None:
    """Stop and forget the in-app server; for tests."""
    global _local_server
    if _local_server is not None:
        _local_server.stop()
    _local_server = None


if __name__ == "__main__":  # pragma: no cover - exercised as a subprocess
    raise SystemExit(main())
