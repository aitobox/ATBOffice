# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Carry an MCP client's stdio conversation to the ATBOffice that is on screen.

An MCP client is configured once, with ``atboffice --mcp``. When the desktop
application is running with its in-app server on, this bridge passes every
JSON-RPC message on to it over loopback HTTP, so the agent works on the
documents the person is looking at.

The bridge knows the transport and nothing about documents: messages go through
unchanged, whichever protocol revision the client speaks. It imports no
``PySide6``, directly or through another module, so it starts at once and never
needs a display.

When the desktop application goes away in the middle of a conversation the
client is told, every time. The bridge never starts editing the same file by
itself: the person may still have it open, and two writers would lose work.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import sys
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, BinaryIO

from atboffice.mcp.discovery import RuntimeInfo
from atboffice.mcp.telemetry import TRANSPORT_BRIDGE

logger = logging.getLogger(__name__)

#: Tells the server how the agent got here; it shows up in the call history.
TRANSPORT_HEADER = "X-ATBOffice-Transport"

SESSION_HEADER = "Mcp-Session-Id"
PROTOCOL_HEADER = "MCP-Protocol-Version"
#: Where a request names its own protocol revision, from 2026-07-28 on.
PROTOCOL_META_KEY = "io.modelcontextprotocol/protocolVersion"
#: The parameter those revisions mirror in the ``Mcp-Name`` header, per method.
NAME_PARAMS = {"tools/call": "name", "prompts/get": "name", "resources/read": "uri"}
#: The revision the bridge itself speaks to open the documents it was given.
BRIDGE_PROTOCOL = "2025-06-18"

#: JSON-RPC error codes.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
SERVER_GONE = -32000

CONNECT_TIMEOUT_S = 5.0
#: How long requests still running may take once the client closed its end.
DRAIN_TIMEOUT_S = 10.0

_GONE = (
    "The ATBOffice desktop MCP server is no longer reachable. Turn it on again in "
    "ATBOffice (Tools > AI Assistant (MCP) Console) and reconnect this MCP server, or run "
    "`atboffice --mcp --headless` to work on files without the desktop application."
)
_MAYBE_DONE = " The request was already sent, so check whether it took effect before repeating it."


class BridgeUnavailableError(RuntimeError):
    """No HTTP client library is installed; it comes with the ``mcp`` extra."""


def load_http_client() -> Any:
    """The HTTP library the installed ``mcp`` SDK uses: ``httpx``, or ``httpx2`` from 2.x on.

    Raises:
        BridgeUnavailableError: Neither is installed.
    """
    try:
        import httpx

        return httpx
    except ImportError:
        logger.debug("httpx is absent; trying httpx2")
    try:
        import httpx2

        return httpx2
    except ImportError as err:
        raise BridgeUnavailableError("The MCP bridge needs the optional 'mcp' dependency") from err


def _header_value(value: str) -> str:
    """``value`` as an HTTP header may carry it, by the protocol's own encoding."""
    plain = re.fullmatch(r"[\x20-\x7E]*", value) and value == value.strip()
    if plain and not re.fullmatch(r"=\?base64\?.*\?=", value):
        return value
    return f"=?base64?{base64.b64encode(value.encode('utf-8')).decode('ascii')}?="


def _own_revision(message: dict[str, Any]) -> str | None:
    """The protocol revision a message names itself, or None before 2026-07-28."""
    params = message.get("params")
    meta = params.get("_meta") if isinstance(params, dict) else None
    revision = meta.get(PROTOCOL_META_KEY) if isinstance(meta, dict) else None
    return revision if isinstance(revision, str) else None


def _error(request_id: Any, code: int, text: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": text}}


async def _event_lines(chunks: AsyncIterator[bytes]) -> AsyncIterator[str]:
    """The lines of an event stream, which end in LF or CRLF and nothing else.

    The HTTP library's own line reader also splits at characters such as U+2028,
    which stand unescaped in JSON whenever a document contains them.
    """
    rest = b""
    async for chunk in chunks:
        *lines, rest = (rest + chunk).split(b"\n")
        for line in lines:
            yield line.removesuffix(b"\r").decode("utf-8", errors="replace")
    if rest:
        yield rest.decode("utf-8", errors="replace")


async def sse_messages(chunks: AsyncIterator[bytes]) -> AsyncIterator[dict[str, Any]]:
    """The JSON-RPC messages in a ``text/event-stream`` body."""
    data: list[str] = []
    async for line in _event_lines(chunks):
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
            continue
        if line or not data:
            continue  # An id, a comment or an event name; or an empty event.
        payload, data = "\n".join(data), []
        if not payload.strip():
            continue  # A priming event carries an id and no message.
        try:
            message = json.loads(payload)
        except ValueError:
            logger.warning("Skipping an unreadable message from the server")
            continue
        if isinstance(message, dict):
            yield message


class StdioBridge:
    """One client's conversation, passed on to one running ATBOffice."""

    def __init__(
        self,
        info: RuntimeInfo,
        emit: Callable[[dict[str, Any]], None],
        *,
        client: Any | None = None,
    ) -> None:
        self._info = info
        self._emit = emit
        self._http = load_http_client()
        self._client = client if client is not None else self._make_client()
        self._session_id: str | None = None
        self._protocol: str | None = None
        self._running: dict[str, asyncio.Task[None]] = {}
        self._stream: asyncio.Task[None] | None = None

    def _make_client(self) -> Any:
        """A client that talks to the loopback address and nothing in between."""
        return self._http.AsyncClient(
            headers={
                "Authorization": f"Bearer {self._info.token}",
                TRANSPORT_HEADER: TRANSPORT_BRIDGE,
                "Accept": "application/json, text/event-stream",
            },
            # An export may take minutes; only connecting has a limit.
            timeout=self._http.Timeout(None, connect=CONNECT_TIMEOUT_S),
            # A proxy or a .netrc must not get between two local processes.
            trust_env=False,
        )

    # -- client to server --------------------------------------------------------

    async def handle_line(self, line: bytes) -> None:
        """Pass on one line from the client."""
        if not line.strip():
            return
        try:
            message = json.loads(line)
        except ValueError:
            self._emit(_error(None, PARSE_ERROR, "Parse error"))
            return
        if not isinstance(message, dict):
            self._emit(_error(None, INVALID_REQUEST, "Expected a single JSON-RPC message"))
            return
        await self.handle(message)

    async def handle(self, message: dict[str, Any]) -> None:
        """Pass on one message; a request is answered from its own task.

        The handshake and notifications are waited for, so nothing overtakes
        them. Requests are not, so a cancellation can catch up with one.
        """
        method, request_id = message.get("method"), message.get("id")
        if method is None or request_id is None:
            if method == "notifications/cancelled" and self._cancel(message):
                return
            await self._post(message)
            if method == "notifications/initialized" and self._session_id is not None:
                self._stream = asyncio.create_task(self._listen())
            return
        if method == "initialize":
            await self._post(message)
            return
        key = json.dumps(request_id)
        task = asyncio.create_task(self._post(message))
        self._running[key] = task

        def forget(done: asyncio.Task[None]) -> None:
            if self._running.get(key) is done:
                del self._running[key]

        task.add_done_callback(forget)

    def _cancel(self, message: dict[str, Any]) -> bool:
        """From 2026-07-28 on, a request is cancelled by ending its HTTP exchange."""
        if _own_revision(message) is None and self._protocol is not None:
            return False
        params = message.get("params") or {}
        task = self._running.get(json.dumps(params.get("requestId")))
        if task is not None:
            task.cancel()
        return True

    def _headers(self, message: dict[str, Any]) -> dict[str, str]:
        """The headers that go with one message, in the client's own revision."""
        own = _own_revision(message)
        if own is not None:
            headers = {PROTOCOL_HEADER: own}
            method = message.get("method")
            if isinstance(method, str):
                headers["Mcp-Method"] = method
                name = message["params"].get(NAME_PARAMS.get(method, ""))
                if isinstance(name, str):
                    headers["Mcp-Name"] = _header_value(name)
            return headers
        headers = {}
        if self._session_id is not None and message.get("method") != "initialize":
            headers[SESSION_HEADER] = self._session_id
            if self._protocol is not None:
                headers[PROTOCOL_HEADER] = self._protocol
        return headers

    async def _post(self, message: dict[str, Any]) -> None:
        """Send one message and pass every answer back.

        A request always gets an answer: the server's, or an error saying why
        there is none.
        """
        request_id = message.get("id") if "method" in message else None
        sent = False
        try:
            async with self._client.stream(
                "POST", self._info.url, json=message, headers=self._headers(message)
            ) as response:
                sent = True
                if message.get("method") == "initialize":
                    self._session_id = response.headers.get(SESSION_HEADER) or self._session_id
                if response.status_code >= 400:
                    await self._refused(response, request_id)
                    return
                if request_id is None and response.status_code == 202:
                    return  # A notification was accepted; there is no answer to read.
                answered = False
                kind = response.headers.get("content-type", "").lower()
                if kind.startswith("text/event-stream"):
                    async for reply in sse_messages(response.aiter_bytes()):
                        answered = self._reply(message, reply) or answered
                elif kind.startswith("application/json"):
                    reply = json.loads(await response.aread())
                    if isinstance(reply, dict):
                        answered = self._reply(message, reply)
                if request_id is not None and not answered:
                    self._emit(_error(request_id, SERVER_GONE, _GONE + _MAYBE_DONE))
        except self._http.ConnectError:
            self._lost(request_id, _GONE)
        except (self._http.HTTPError, ValueError):
            # Broken off half-way, or an answer that is not JSON.
            logger.debug("The exchange with ATBOffice failed", exc_info=True)
            self._lost(request_id, _GONE + (_MAYBE_DONE if sent or request_id is not None else ""))

    def _reply(self, asked: dict[str, Any], reply: dict[str, Any]) -> bool:
        """Pass one message to the client; whether it answers what was ``asked``."""
        answers = "method" not in reply and reply.get("id") == asked.get("id")
        if answers and asked.get("method") == "initialize":
            agreed = (reply.get("result") or {}).get("protocolVersion")
            self._protocol = agreed if isinstance(agreed, str) else None
        self._emit(reply)
        return answers

    async def _refused(self, response: Any, request_id: Any) -> None:
        """Turn an HTTP error into the JSON-RPC error the client can act on."""
        if response.status_code in (401, 403) or (
            response.status_code == 404 and self._session_id is not None
        ):
            # Another run of the application, with another token and no memory of us.
            self._lost(request_id, _GONE)
            return
        try:
            body = json.loads(await response.aread())
            error = body["error"]
            code, text = int(error["code"]), str(error["message"])
        except (ValueError, KeyError, TypeError):
            code, text = SERVER_GONE, f"ATBOffice answered with HTTP {response.status_code}"
            error = {"code": code, "message": text}
        if request_id is None:
            logger.warning("ATBOffice refused a notification: %s", text)
        else:
            self._emit({"jsonrpc": "2.0", "id": request_id, "error": error})

    def _lost(self, request_id: Any, text: str) -> None:
        logger.warning("%s", text)
        if request_id is not None:
            self._emit(_error(request_id, SERVER_GONE, text))

    # -- server to client --------------------------------------------------------

    async def _listen(self) -> None:
        """Hold the server's own message stream open while the client is there.

        This is also what keeps the session from timing out, and what makes the
        status bar show an agent as connected between two calls.
        """
        headers = {SESSION_HEADER: self._session_id or "", "Accept": "text/event-stream"}
        if self._protocol is not None:
            headers[PROTOCOL_HEADER] = self._protocol
        try:
            async with self._client.stream("GET", self._info.url, headers=headers) as response:
                if response.status_code != 200:
                    logger.debug("No server stream: HTTP %s", response.status_code)
                    return
                async for message in sse_messages(response.aiter_bytes()):
                    self._emit(message)
        except self._http.HTTPError:
            # The next request finds out what happened and tells the client.
            logger.debug("The server stream ended", exc_info=True)

    # -- the end -------------------------------------------------------------------

    async def finish(self) -> None:
        """Let running requests end, then close the session."""
        if self._running:
            _done, late = await asyncio.wait(list(self._running.values()), timeout=DRAIN_TIMEOUT_S)
            for task in late:
                task.cancel()
        if self._stream is not None:
            self._stream.cancel()
            await asyncio.gather(self._stream, return_exceptions=True)
        if self._session_id is not None:
            try:
                await self._client.delete(
                    self._info.url, headers={SESSION_HEADER: self._session_id}, timeout=2.0
                )
            except self._http.HTTPError:
                logger.debug("Could not close the session", exc_info=True)
        await self._client.aclose()


async def open_paths(info: RuntimeInfo, paths: list[str]) -> None:
    """Open documents in the running application, before the client's first message.

    Uses a session of the bridge's own, so the client's conversation stays
    exactly what the client made it. A path that cannot be opened is logged.
    """
    answers: dict[Any, dict[str, Any]] = {}
    bridge = StdioBridge(info, lambda message: answers.update({message.get("id"): message}))
    hello = {
        "protocolVersion": BRIDGE_PROTOCOL,
        "capabilities": {},
        "clientInfo": {"name": "atboffice-bridge", "version": info.version or "0"},
    }
    try:
        await bridge.handle(
            {"jsonrpc": "2.0", "id": "hello", "method": "initialize", "params": hello}
        )
        await bridge.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
        for path in paths:
            # The application has its own working directory; ours is the client's.
            absolute = str(Path(path).expanduser().absolute())
            await bridge._post(
                {
                    "jsonrpc": "2.0",
                    "id": path,
                    "method": "tools/call",
                    "params": {"name": "open_document", "arguments": {"path": absolute}},
                }
            )
            problem = _open_problem(answers.get(path))
            if problem:
                logger.warning("Could not open %s: %s", path, problem)
    finally:
        await bridge.finish()


def _open_problem(answer: dict[str, Any] | None) -> str:
    """Why ``open_document`` failed, or an empty string when it did not."""
    if answer is None:
        return "no answer"
    if "error" in answer:
        return str(answer["error"].get("message", answer["error"]))
    try:
        outcome = json.loads(answer["result"]["content"][0]["text"])
        return "" if outcome.get("ok") else str(outcome["error"]["message"])
    except (KeyError, IndexError, TypeError, ValueError):
        return "unexpected answer"


async def serve(info: RuntimeInfo, paths: list[str], stdin: BinaryIO, stdout: BinaryIO) -> None:
    """Bridge ``stdin`` and ``stdout`` until the client closes its end."""

    def emit(message: dict[str, Any]) -> None:
        stdout.write(json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n")
        stdout.flush()

    if paths:
        await open_paths(info, paths)

    loop = asyncio.get_running_loop()
    lines: asyncio.Queue[bytes | None] = asyncio.Queue()

    def read() -> None:
        # A thread, because Windows cannot wait on a pipe from the event loop.
        try:
            for line in iter(stdin.readline, b""):
                loop.call_soon_threadsafe(lines.put_nowait, line)
        except (OSError, ValueError):
            logger.debug("Standard input ended abruptly", exc_info=True)
        finally:
            try:
                loop.call_soon_threadsafe(lines.put_nowait, None)
            except RuntimeError:
                logger.debug("The bridge ended before its input did")

    threading.Thread(target=read, name="atboffice-mcp-stdin", daemon=True).start()
    bridge = StdioBridge(info, emit)
    try:
        while (line := await lines.get()) is not None:
            await bridge.handle_line(line)
    finally:
        await bridge.finish()


def run_bridge(info: RuntimeInfo, paths: list[str]) -> int:
    """Serve one MCP client on this process's standard streams; returns the exit code."""
    try:
        asyncio.run(serve(info, paths, sys.stdin.buffer, sys.stdout.buffer))
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        logger.debug("The MCP client went away")
    return 0
