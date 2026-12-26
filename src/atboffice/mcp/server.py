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

import itertools
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from atboffice.mcp import discovery, telemetry

if TYPE_CHECKING:
    from atboffice.mcp.tools import ToolSurface

logger = logging.getLogger(__name__)

#: Name the server reports to a client.
SERVER_NAME = "atboffice"

#: What an agent is told about the server as a whole.
INSTRUCTIONS = (
    "ATBOffice exposes a small generic tool surface instead of one tool "
    "per editor command. Call list_sessions or open_document, then "
    "read_document_overview. Call list_commands for a document, then "
    "describe_command for the schema, then execute_command. Pass "
    "expected_revision so a concurrent edit by the person is reported "
    "rather than overwritten."
)

#: The in-app server binds this address and no other.
LOCALHOST = "127.0.0.1"

#: Default port for the in-app server; 0 asks the OS for a free one.
DEFAULT_PORT = 7345

#: How long :meth:`LocalMcpServer.start` waits for the server to accept requests.
START_TIMEOUT_S = 15.0
#: How long a stopping server gives an agent's open stream to end by itself.
GRACEFUL_STOP_S = 2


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
            "create_document",
            "Create an empty document: kind is writer, spreadsheet or presentation. "
            "Pass the absolute path to save it to later, and show=true for a window.",
            surface.create_document,
        ),
        ToolDefinition(
            "open_document",
            "Open a document from disk by its absolute path. A file already open on screen returns "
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
            "Write an open document to disk, optionally to a new absolute path. "
            "Pass overwrite=true to replace another existing file.",
            surface.save_document,
        ),
        ToolDefinition(
            "export_document",
            "Write an open document to an absolute path in another format (pdf, png, "
            "or any format its editor saves) without changing the document itself. "
            "Options for pdf and png: page, dpi, sheet, all_sheets.",
            surface.export_document,
        ),
        ToolDefinition(
            "close_document",
            "Close an open document. Unsaved changes are kept unless you pass discard=true.",
            surface.close_document,
        ),
        ToolDefinition(
            "read_document_overview",
            "Get a document's structure (headings, sheets or slides) and the current "
            "selection in one call. Start here.",
            surface.read_document_overview,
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
        ToolDefinition(
            "get_runtime_status",
            "Say whether you are working in the person's running ATBOffice or headlessly, "
            "and what they allow.",
            surface.get_runtime_status,
        ),
    ]


def _register_resources(server: Any, surface: ToolSurface) -> None:
    """The read-only resources: what is open, and what one document holds.

    They answer with the same JSON as the tools of the same name.
    """

    def answer(call: Callable[[], dict[str, Any]]) -> str:
        return json.dumps(surface.host.run(call), ensure_ascii=False, default=str)

    @server.resource(  # type: ignore[untyped-decorator]
        "atboffice://sessions",
        name="sessions",
        description="The documents ATBOffice has open.",
        mime_type="application/json",
    )
    def sessions() -> str:
        return answer(surface.list_sessions)

    @server.resource(  # type: ignore[untyped-decorator]
        "atboffice://session/{session_id}/overview",
        name="session_overview",
        description="One document's structure and the current selection.",
        mime_type="application/json",
    )
    def session_overview(session_id: str) -> str:
        return answer(lambda: surface.read_document_overview(session_id))


def build_server(surface: ToolSurface | None = None, *, name: str = SERVER_NAME) -> Any:
    """Build an MCP server exposing the generic tools.

    Raises:
        McpUnavailableError: The optional ``mcp`` SDK is not installed.
    """
    from atboffice import __version__ as atboffice_version
    from atboffice.mcp.tools import ToolSurface

    server_class = _load_server_class()
    tools = ToolSurface() if surface is None else surface
    try:
        server = server_class(
            name=name,
            version=atboffice_version,
            instructions=INSTRUCTIONS,
        )
    except TypeError:
        # mcp 1.x FastMCP takes no version.
        server = server_class(name, instructions=INSTRUCTIONS)

    record = _recorder(tools)
    for definition in tool_definitions(tools):
        _register_tool(server, definition, tools.host.run, record)
    _register_resources(server, tools)
    return server


#: Runs a tool, given its name, arguments and body, and keeps a record of the call.
Recorder = Callable[[str, dict[str, Any], Callable[[], dict[str, Any]]], dict[str, Any]]


def _recorder(surface: ToolSurface) -> Recorder:
    """Keeps every call to ``surface`` in the process's call history."""

    def undoable(command: str) -> bool:
        spec = surface.bus.registry.get(command)
        return spec is not None and spec.records_undo

    def record(
        tool: str, arguments: dict[str, Any], run: Callable[[], dict[str, Any]]
    ) -> dict[str, Any]:
        return telemetry.get_call_history().call(
            tool, arguments, run, session=surface.sessions.get, undoable=undoable
        )

    return record


def _register_tool(
    server: Any,
    definition: ToolDefinition,
    dispatch: Callable[[Callable[[], Any]], Any] = lambda call: call(),
    record: Recorder = lambda tool, arguments, run: run(),
) -> None:
    """Attach one tool to ``server``, keeping its name and docstring.

    ``dispatch`` runs the tool on the thread its host requires, and ``record``
    notes the call and its outcome.
    """
    call = definition.call

    def attempt(kwargs: dict[str, Any]) -> dict[str, Any]:
        try:
            result: dict[str, Any] = dispatch(lambda: call(**kwargs))
            return result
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

    async def run(**kwargs: Any) -> dict[str, Any]:
        # On a worker thread whichever SDK it is: 1.x would run a plain function
        # on the event loop, and nobody could connect while a tool is working.
        from anyio import to_thread

        return await to_thread.run_sync(
            lambda: record(definition.name, kwargs, lambda: attempt(kwargs))
        )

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
    from atboffice.mcp.cli import run_mcp_cli

    return run_mcp_cli(argv, prog="atboffice-mcp")


# -- in-app localhost transport -------------------------------------------------


@dataclass
class LocalServerStatus:
    """What the status bar and the Options dialog show about the in-app server.

    Attributes:
        running: Whether the server is listening.
        host: Always ``127.0.0.1`` when running.
        port: The port it listens on.
        token: The bearer token generated for this run. The person copies it
            into their agent; on disk it exists only in the discovery file,
            which their account alone can read, while the server runs.
        agents_connected: How many agents are connected right now.
        last_error: Why the server is not listening although it was asked to,
            empty otherwise.
        restrict_to_open_documents: Whether agents may only touch documents the
            person has open.
    """

    running: bool = False
    host: str = ""
    port: int = 0
    token: str = ""
    agents_connected: int = 0
    last_error: str = ""
    restrict_to_open_documents: bool = False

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
        self._connections: dict[str, int] = {}
        self._anonymous = itertools.count(1)
        self._listeners: list[Callable[[LocalServerStatus], None]] = []
        #: The port really bound, which differs from ``port`` when that is 0.
        self._bound_port = 0
        self._last_error = ""
        self._restrict_to_open_documents = False

    # -- status ---------------------------------------------------------------

    @property
    def running(self) -> bool:
        """Whether the server is listening."""
        thread = self._thread
        return thread is not None and thread.is_alive() and self._bound_port != 0

    @property
    def token(self) -> str:
        """The bearer token for this run."""
        return self._token

    def status(self) -> LocalServerStatus:
        """A snapshot for the UI."""
        return LocalServerStatus(
            running=self.running,
            host=self.host if self.running else "",
            port=self._bound_port if self.running else 0,
            token=self._token,
            agents_connected=len(self._connections),
            last_error=self._last_error,
            restrict_to_open_documents=self._restrict_to_open_documents,
        )

    @property
    def restrict_to_open_documents(self) -> bool:
        """Whether agents may only touch documents the person has open."""
        return self._restrict_to_open_documents

    def set_restrict_to_open_documents(self, restrict: bool) -> None:
        """Change the restriction, also while the server is running."""
        with self._lock:
            if restrict == self._restrict_to_open_documents:
                return
            self._restrict_to_open_documents = restrict
            if self.running:
                self._publish()
        self._notify()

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

    def agent_connected(self, session: str | None = None) -> str:
        """An agent opened a connection; the status bar says so.

        One agent may hold several connections, a stream it listens on and the
        call it is making; they count once when they name the same ``session``.
        Returns the key to pass to :meth:`agent_disconnected`.
        """
        with self._lock:
            key = session or f"anonymous-{next(self._anonymous)}"
            self._connections[key] = self._connections.get(key, 0) + 1
            changed = self._connections[key] == 1
        if changed:
            self._notify()
        return key

    def agent_disconnected(self, key: str | None = None) -> None:
        """An agent's connection closed; the latest one when ``key`` is omitted."""
        with self._lock:
            if key is None:
                key = next(reversed(self._connections), "")
            left = self._connections.get(key, 0) - 1
            if left > 0:
                self._connections[key] = left
                return
            self._connections.pop(key, None)
        self._notify()

    # -- lifecycle -------------------------------------------------------------

    def start(self) -> LocalServerStatus:
        """Start listening and return the status, token included.

        Returns once the server accepts requests. When it cannot listen, a port
        another program holds for one, the status says so in ``last_error`` and
        ``running`` is False.

        Raises:
            McpUnavailableError: The optional ``mcp`` SDK is not installed.
        """
        with self._lock:
            if self.running:
                return self.status()
            self._last_error = ""
            app = self._build_app()
            try:
                listener = self._bind()
            except OSError as err:
                logger.warning("The in-app MCP server cannot use port %s: %s", self.port, err)
                self._last_error = err.strerror or str(err)
            else:
                self._launch(app, listener)
        self._notify()
        return self.status()

    def _launch(self, app: Any, listener: socket.socket) -> None:
        """Serve ``app`` on ``listener`` from a thread, and wait until it answers."""
        try:
            instance = self._make_uvicorn(app)
        except ImportError as err:
            logger.exception("The in-app MCP server needs uvicorn")
            listener.close()
            self._last_error = str(err)
            return
        self._uvicorn = instance
        self._token = secrets.token_urlsafe(32)
        port = int(listener.getsockname()[1])
        thread = threading.Thread(
            target=self._serve, args=(instance, listener), name="atboffice-mcp", daemon=True
        )
        self._thread = thread
        thread.start()

        deadline = time.monotonic() + START_TIMEOUT_S
        while (
            not (instance.started or instance.should_exit)
            and thread.is_alive()
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        if not instance.started or instance.should_exit or not thread.is_alive():
            instance.should_exit = True
            self._forget_run()
            self._last_error = self._last_error or "The server did not start"
            return
        self._bound_port = port
        self._publish()

    def stop(self) -> None:
        """Stop listening and forget the token."""
        with self._lock:
            server = self._uvicorn
            thread = self._thread
            was_running = self.running
            self._forget_run()
            self._last_error = ""
            if was_running:
                discovery.remove_runtime_file()
        if server is not None:
            server.should_exit = True
        if thread is not None and thread is not threading.current_thread():
            self._join(thread)
            if thread.is_alive() and server is not None:
                server.force_exit = True
        self._notify()

    @staticmethod
    def _join(thread: threading.Thread) -> None:
        """Wait for the server's thread, which may itself wait for this one.

        A tool call in progress is blocked until the GUI thread has run it, and
        the GUI thread is usually who stops the server.
        """
        from atboffice.control.commands import get_command_bus

        deadline = time.monotonic() + GRACEFUL_STOP_S + 3
        while thread.is_alive() and time.monotonic() < deadline:
            thread.join(timeout=0.02)
            get_command_bus().run_waiting_calls()

    def report_problem(self, problem: str) -> None:
        """Say why the server could not be started, to whoever watches its status."""
        logger.warning("The in-app MCP server did not start: %s", problem)
        self._last_error = problem
        self._notify()

    def _forget_run(self) -> None:
        """Clear everything that belonged to one run of the server."""
        self._uvicorn = None
        self._thread = None
        self._token = ""
        self._connections.clear()
        self._bound_port = 0

    def _publish(self) -> None:
        """Tell ``atboffice --mcp`` where this server is.

        Without the file the server still works for a client given the URL and
        token by hand, so a full disk is logged rather than fatal.
        """
        try:
            discovery.write_runtime_file(
                host=self.host,
                port=self._bound_port,
                token=self._token,
                restrict_to_open_documents=self._restrict_to_open_documents,
            )
        except OSError:
            logger.exception("Could not write the MCP discovery file")

    def _bind(self) -> socket.socket:
        """The listening socket, taken here so a used port is known at once."""
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform == "win32":
                # SO_REUSEADDR on Windows would let another program share the port.
                listener.setsockopt(
                    socket.SOL_SOCKET,
                    socket.SO_EXCLUSIVEADDRUSE,  # type: ignore[attr-defined]
                    1,
                )
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.host, self.port))
            listener.listen(128)
            listener.setblocking(False)
        except BaseException:
            listener.close()
            raise
        return listener

    def _build_app(self) -> Any:
        """The ASGI app, wrapped so every request must carry the token."""
        from atboffice.mcp.host import LiveGuiHost
        from atboffice.mcp.tools import ToolSurface

        surface = self._surface if self._surface is not None else ToolSurface()
        # Made here, before any call: the first one arrives on a worker thread,
        # which is no place to load the editors' commands.
        surface.bus  # noqa: B018
        server = build_server(surface.with_host(LiveGuiHost(self)))
        app = server.streamable_http_app()
        return TokenGuard(app, self)

    def _make_uvicorn(self, app: Any) -> Any:
        """A uvicorn server for ``app``; the socket is already bound."""
        import uvicorn

        return uvicorn.Server(
            uvicorn.Config(
                app,
                host=self.host,
                port=self.port,
                # No log_config: uvicorn's default writes to stdout and stderr,
                # which a windowed application may not have.
                log_config=None,
                log_level="warning",
                lifespan="on",
                timeout_graceful_shutdown=GRACEFUL_STOP_S,
            )
        )

    def _serve(self, instance: Any, listener: socket.socket) -> None:
        """Run uvicorn until :meth:`stop` asks it to exit."""
        problem = ""
        try:
            instance.run(sockets=[listener])
        except (Exception, SystemExit) as err:  # uvicorn exits when startup fails
            logger.exception("The in-app MCP server stopped unexpectedly")
            problem = str(err) or type(err).__name__
            # Read by a start() that is still waiting, which holds the lock.
            self._last_error = problem
            instance.should_exit = True
        finally:
            listener.close()
        if instance.should_exit and not problem:
            return
        # Nobody asked it to stop, so nobody else will clean up after it.
        with self._lock:
            if self._uvicorn is not instance:
                return
            self._forget_run()
            self._last_error = problem or "The server stopped unexpectedly"
            discovery.remove_runtime_file()
        self._notify()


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
        if kind == "http" and scope.get("path") == discovery.HEALTH_PATH:
            await self._answer_health(send)
            return
        named = dict(scope.get("headers") or ()).get(b"mcp-session-id", b"")
        agent = self.server.agent_connected(named.decode("latin-1"))
        transport = telemetry.current_transport.set(self._transport(scope))
        try:
            await self.app(scope, receive, send)
        finally:
            telemetry.current_transport.reset(transport)
            self.server.agent_disconnected(agent)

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
    def _transport(scope: Any) -> str:
        """How the agent says it got here; only the bridge says anything."""
        named = dict(scope.get("headers") or ()).get(b"x-atboffice-transport", b"")
        if named.decode("latin-1").strip().lower() == telemetry.TRANSPORT_BRIDGE:
            return telemetry.TRANSPORT_BRIDGE
        return telemetry.TRANSPORT_HTTP

    @staticmethod
    async def _answer_health(send: Any) -> None:
        """Say which process this is; a probe is not an agent, so nothing lights up."""
        from atboffice import __version__

        body = json.dumps(
            {
                "name": discovery.HEALTH_NAME,
                "status": "ok",
                "pid": os.getpid(),
                "version": __version__,
            }
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": body})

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


def current_local_server() -> LocalMcpServer | None:
    """The in-app server if anything has asked for it yet, without creating it."""
    return _local_server


def reset_local_server() -> None:
    """Stop and forget the in-app server; for tests."""
    global _local_server
    if _local_server is not None:
        _local_server.stop()
    _local_server = None


if __name__ == "__main__":  # pragma: no cover - exercised as a subprocess
    raise SystemExit(main())
