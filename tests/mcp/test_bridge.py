# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #1066: the stdio-to-loopback bridge behind ``atboffice --mcp``."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from atboffice.mcp import cli, discovery
from atboffice.mcp.discovery import RuntimeInfo
from atboffice.mcp.server import LocalMcpServer, mcp_available
from atboffice.mcp.tools import ToolSurface

pytestmark = pytest.mark.skipif(
    not mcp_available(), reason="the optional 'mcp' dependency is not installed"
)

SRC = Path(__file__).resolve().parents[2] / "src"


def _request(request_id: Any, method: str, **params: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}


def _call(request_id: Any, tool: str, **arguments: Any) -> dict[str, Any]:
    return _request(request_id, "tools/call", name=tool, arguments=arguments)


HELLO = [
    _request(
        0,
        "initialize",
        protocolVersion="2025-06-18",
        capabilities={},
        clientInfo={"name": "tests", "version": "1"},
    ),
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
]


def _converse(
    info: RuntimeInfo, messages: list[Any], paths: list[str] | None = None
) -> list[dict[str, Any]]:
    """Run the bridge over ``messages`` and return what the client would read."""
    from atboffice.mcp.bridge import serve

    lines = [m if isinstance(m, bytes) else json.dumps(m).encode() + b"\n" for m in messages]
    out = io.BytesIO()
    asyncio.run(serve(info, paths or [], io.BytesIO(b"".join(lines)), out))
    return [json.loads(line) for line in out.getvalue().splitlines()]


def _converse_live(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    """The same against a server in this process, whose tools run on this (GUI) thread."""
    from concurrent.futures import ThreadPoolExecutor

    from PySide6.QtCore import QCoreApplication

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(_converse, *args, **kwargs)
        while not future.done():
            QCoreApplication.processEvents()
        return future.result()


def _by_id(answers: list[dict[str, Any]]) -> dict[Any, dict[str, Any]]:
    return {answer.get("id"): answer for answer in answers}


def _tool_result(answer: dict[str, Any]) -> dict[str, Any]:
    return dict(json.loads(answer["result"]["content"][0]["text"]))


# -- a scripted server, for exact control over what comes back -------------------------


class _Script:
    """An HTTP server that records requests and answers by a test's rule."""

    def __init__(self, respond: Any) -> None:
        self.requests: list[tuple[str, dict[str, str], Any]] = []
        script = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _serve(self) -> None:
                size = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(size)) if size else None
                headers = {k.lower(): v for k, v in self.headers.items()}
                script.requests.append((self.command, headers, body))
                status, kind, payload, extra = respond(self.command, body)
                self.send_response(status)
                self.send_header("content-type", kind)
                self.send_header("content-length", str(len(payload)))
                for name, value in extra.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(payload)

            do_POST = do_GET = do_DELETE = _serve  # noqa: N815

            def log_message(self, *args: Any) -> None:
                """Keep the test output quiet."""

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    @property
    def info(self) -> RuntimeInfo:
        port = self.http.server_address[1]
        return RuntimeInfo(1, "127.0.0.1", port, f"http://127.0.0.1:{port}/mcp", "the-token")

    def close(self) -> None:
        self.http.shutdown()
        self.http.server_close()


@pytest.fixture
def script() -> Iterator[Any]:
    running: list[_Script] = []

    def start(respond: Any) -> _Script:
        running.append(_Script(respond))
        return running[-1]

    yield start
    for server in running:
        server.close()


def _json(
    message: Any, status: int = 200, **headers: str
) -> tuple[int, str, bytes, dict[str, str]]:
    return status, "application/json", json.dumps(message).encode(), headers


def _sse(*events: str) -> tuple[int, str, bytes, dict[str, str]]:
    return 200, "text/event-stream", "".join(events).encode(), {}


def _answer(body: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "2025-06-18"}}


def test_the_session_and_credentials_travel_with_every_message(script: Any) -> None:
    def respond(method: str, body: Any) -> Any:
        if method != "POST":
            return 405, "text/plain", b"", {}
        if "id" not in body:
            return 202, "text/plain", b"", {}
        extra = {"mcp-session-id": "s-1"} if body["method"] == "initialize" else {}
        status, kind, payload, _ = _json(_answer(body))
        return status, kind, payload, extra

    server = script(respond)
    answers = _converse(server.info, [*HELLO, _request("a", "ping")])

    assert [a["id"] for a in answers] == [0, "a"]
    assert all(h["authorization"] == "Bearer the-token" for _, h, _ in server.requests)
    assert all(h["x-atboffice-transport"] == "stdio-bridge" for _, h, _ in server.requests)
    posts = [(b.get("method"), h) for m, h, b in server.requests if m == "POST"]
    assert "mcp-session-id" not in posts[0][1]
    for _method, headers in posts[1:]:
        assert headers["mcp-session-id"] == "s-1"
        assert headers["mcp-protocol-version"] == "2025-06-18"
    assert server.requests[-1][0] == "DELETE"


def test_an_event_stream_passes_every_message_on(script: Any) -> None:
    """Progress notifications arrive before the answer, in order."""
    progress = {"jsonrpc": "2.0", "method": "notifications/progress", "params": {"progress": 1}}

    def respond(method: str, body: Any) -> Any:
        answer = json.dumps({"jsonrpc": "2.0", "id": body["id"], "result": {"text": "由助手"}})
        head, tail = answer[:20], answer[20:]
        assert head + tail == answer
        return _sse(
            "id: 1\ndata: \n\n",
            ": a comment\n\n",
            f"event: message\ndata: {json.dumps(progress)}\n\n",
            f"event: message\ndata: {answer}\n\n",
        )

    answers = _converse(script(respond).info, [_request(5, "tools/list")])
    assert answers == [progress, {"jsonrpc": "2.0", "id": 5, "result": {"text": "由助手"}}]


def test_characters_that_break_lines_elsewhere_do_not_break_messages(script: Any) -> None:
    """Text pasted from the web is full of them, and JSON may carry them unescaped."""
    text = "a\u2028b\u2029c\u0085d\x0ce"
    answer = {"jsonrpc": "2.0", "id": 5, "result": {"text": text}}
    body = f"event: message\r\ndata: {json.dumps(answer, ensure_ascii=False)}\r\n\r\n"
    assert "\u2028" in body
    assert _converse(script(lambda method, sent: _sse(body)).info, [_request(5, "x")]) == [answer]


def test_an_accepted_notification_is_not_a_failure(
    script: Any, caplog: pytest.LogCaptureFixture
) -> None:
    server = script(lambda method, body: (202, "application/json", b"", {}))
    assert _converse(server.info, [{"jsonrpc": "2.0", "method": "notifications/x"}]) == []
    assert caplog.text == ""


def test_a_stream_that_ends_without_an_answer_is_an_error(script: Any) -> None:
    answers = _converse(
        script(lambda method, body: _sse(": nothing\n\n")).info, [_request(5, "tools/list")]
    )
    assert answers[0]["id"] == 5
    assert "check whether it took effect" in answers[0]["error"]["message"]


def test_a_json_rpc_error_keeps_its_code_and_gets_the_request_id(script: Any) -> None:
    refusal = {"jsonrpc": "2.0", "id": None, "error": {"code": -32602, "message": "bad params"}}
    answers = _converse(
        script(lambda method, body: _json(refusal, status=400)).info, [_request(9, "tools/call")]
    )
    assert answers == [{"jsonrpc": "2.0", "id": 9, "error": refusal["error"]}]


def test_a_newer_client_keeps_its_own_protocol_revision(script: Any) -> None:
    """From 2026-07-28 each request names its revision and there is no handshake."""
    server = script(lambda method, body: _json({"jsonrpc": "2.0", "id": 1, "result": {}}))
    message = _call(1, "open_document", path="x")
    message["params"]["_meta"] = {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
    message["params"]["name"] = "打开"
    _converse(server.info, [message])

    headers = server.requests[0][1]
    assert headers["mcp-protocol-version"] == "2026-07-28"
    assert headers["mcp-method"] == "tools/call"
    assert headers["mcp-name"] == "=?base64?5omT5byA?="
    assert "mcp-session-id" not in headers


def test_input_that_is_not_a_message_is_answered_not_fatal(script: Any) -> None:
    server = script(lambda method, body: _json({"jsonrpc": "2.0", "id": 1, "result": {}}))
    answers = _converse(server.info, [b"{oops\n", b"\n", b"[]\n", _request(1, "ping")])
    assert [a.get("error", {}).get("code") for a in answers] == [-32700, -32600, None]


# -- the real in-app server --------------------------------------------------------------


@pytest.fixture
def desktop(surface: ToolSurface, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """A running in-app server with a discovery file of its own."""
    monkeypatch.setenv(discovery.RUNTIME_FILE_ENV, str(tmp_path / "runtime.json"))
    server = LocalMcpServer(surface, port=0)
    assert server.start().running is True
    yield server
    server.stop()


def _info() -> RuntimeInfo:
    info = discovery.find_live_server()
    assert info is not None
    return info


def test_a_conversation_reaches_the_running_application(
    desktop: LocalMcpServer, surface: ToolSurface, workbook: Path
) -> None:
    answers = _by_id(
        _converse_live(
            _info(),
            [*HELLO, _request(1, "tools/list"), _call(2, "open_document", path=str(workbook))],
        )
    )
    assert answers[0]["result"]["serverInfo"]["name"] == "atboffice"
    assert {t["name"] for t in answers[1]["result"]["tools"]} >= {"open_document", "undo"}
    opened = _tool_result(answers[2])
    assert opened["ok"] is True
    # The document is open in the application, not in the bridge.
    assert surface.sessions.get(opened["session"]["session_id"]) is not None


def test_paths_are_opened_before_the_first_request(
    desktop: LocalMcpServer,
    workbook: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Relative to the client's directory, which the application does not share."""
    monkeypatch.chdir(tmp_path)
    answers = _by_id(
        _converse_live(
            _info(), [*HELLO, _call(1, "list_sessions")], paths=[workbook.name, "none.xlsx"]
        )
    )
    sessions = _tool_result(answers[1])["sessions"]
    assert [Path(s["path"]) for s in sessions] == [workbook.resolve()]
    assert "Could not open none.xlsx" in caplog.text


def test_a_server_that_stops_is_reported_every_time(
    desktop: LocalMcpServer, surface: ToolSurface, workbook: Path
) -> None:
    """The bridge must never carry on by editing the file itself."""
    info = _info()
    desktop.stop()
    answers = _by_id(
        _converse_live(info, [_call(1, "open_document", path=str(workbook)), _request(2, "ping")])
    )
    for request_id in (1, 2):
        error = answers[request_id]["error"]
        assert error["code"] == -32000
        assert "reconnect" in error["message"]
        assert "--headless" in error["message"]
    assert surface.sessions.sessions == []


def test_a_restarted_server_asks_the_client_to_reconnect(desktop: LocalMcpServer) -> None:
    """Same port, new token: the old conversation is over."""
    info = _info()
    desktop.stop()
    desktop.port = info.port
    assert desktop.start().running is True
    answers = _converse_live(info, [_request(1, "tools/list")])
    assert "reconnect" in answers[0]["error"]["message"]


# -- choosing between the desktop and this process ----------------------------------------


@pytest.fixture
def chosen(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    calls: list[Any] = []

    def bridge(info: RuntimeInfo, paths: list[str]) -> int:
        calls.append(("bridge", paths))
        return 0

    def headless(paths: list[str]) -> int:
        calls.append(("headless", paths))
        return 0

    monkeypatch.setattr("atboffice.mcp.bridge.run_bridge", bridge)
    monkeypatch.setattr(cli, "serve_headless", headless)
    monkeypatch.setattr(logging, "basicConfig", lambda **kwargs: None)
    return calls


def test_a_running_application_is_used(desktop: LocalMcpServer, chosen: list[Any]) -> None:
    assert cli.run_mcp_cli(["a.docx"]) == 0
    assert chosen == [("bridge", ["a.docx"])]


def test_headless_ignores_a_running_application(desktop: LocalMcpServer, chosen: list[Any]) -> None:
    assert cli.run_mcp_cli(["--headless", "a.docx"]) == 0
    assert chosen == [("headless", ["a.docx"])]


def test_without_an_application_the_files_are_edited_here(
    chosen: list[Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(discovery.RUNTIME_FILE_ENV, str(tmp_path / "none.json"))
    assert cli.run_mcp_cli(["a.docx"]) == 0
    assert chosen == [("headless", ["a.docx"])]


def test_the_bridge_never_loads_qt() -> None:
    """Neither by itself nor through anything it imports, down to the entry point."""
    code = (
        "import sys\n"
        "import atboffice.__main__, atboffice.mcp.cli, atboffice.mcp.bridge, "
        "atboffice.mcp.discovery\n"
        "atboffice.mcp.bridge.load_http_client()\n"
        "assert atboffice.mcp.discovery.find_live_server() is None\n"
        "loaded = [m for m in sys.modules if m.startswith(('PySide6', 'shiboken6'))]\n"
        "assert not loaded, loaded\n"
    )
    subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        timeout=60,
        env={
            "PYTHONPATH": str(SRC),
            "PATH": "",
            "SYSTEMROOT": "C:\\Windows",
            discovery.RUNTIME_FILE_ENV: "does-not-exist.json",
        },
    )
