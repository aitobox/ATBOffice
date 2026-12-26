# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Connect to ATBOffice the way an MCP client would, and say whether it works.

Runs the command a client is given, completes the handshake and lists the
tools. The MCP Console offers it as a connection test, and the package smoke
tests run it against a build::

    python -m atboffice.mcp.self_test /path/to/ATBOffice --mcp --headless
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

TIMEOUT_S = 60.0


@dataclass(frozen=True)
class SelfTestResult:
    """How the attempt went; ``problem`` is empty when it worked."""

    server: str = ""
    version: str = ""
    tools: tuple[str, ...] = ()
    problem: str = ""

    @property
    def ok(self) -> bool:
        return not self.problem


def run_self_test(
    command: Sequence[str],
    environment: Mapping[str, str] | None = None,
    *,
    timeout: float = TIMEOUT_S,
) -> SelfTestResult:
    """Start ``command`` as an MCP server and ask it for its tools."""
    messages = (
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "atboffice-self-test", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    try:
        process = subprocess.Popen(
            list(command),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**os.environ, **(environment or {})},
            # No console window flashes up on Windows.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as err:
        return SelfTestResult(problem=str(err))
    try:
        sent = b"".join(json.dumps(message).encode() + b"\n" for message in messages)
        answers, complaints = _exchange(process, sent, timeout)
    except subprocess.TimeoutExpired:
        return SelfTestResult(problem=f"No answer within {timeout:.0f} seconds")
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
    return _judge(answers, complaints)


def _exchange(process: subprocess.Popen[bytes], sent: bytes, timeout: float) -> tuple[bytes, bytes]:
    """Send everything, keep the input open until both answers came, then end the session.

    A server may drop work still in progress once its input closes, so closing
    it at once would test a race.
    """
    import threading

    assert process.stdin is not None and process.stdout is not None
    received: list[bytes] = []
    complaints: list[bytes] = []
    enough = threading.Event()

    def read() -> None:
        assert process.stdout is not None
        for line in process.stdout:
            received.append(line)
            if _answer_id(line) == 2:
                enough.set()
        enough.set()

    def listen() -> None:
        assert process.stderr is not None
        complaints.append(process.stderr.read())

    readers = [threading.Thread(target=target, daemon=True) for target in (read, listen)]
    for reader in readers:
        reader.start()
    try:
        process.stdin.write(sent)
        process.stdin.flush()
    except OSError:
        enough.set()  # It ended at once; what it said on the way tells why.
    if not enough.wait(timeout):
        raise subprocess.TimeoutExpired(process.args, timeout)
    try:
        process.stdin.close()
    except OSError:
        complaints.append(b"")
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
    for reader in readers:
        reader.join(timeout=5)
    return b"".join(received), b"".join(complaints)


def _answer_id(line: bytes) -> object:
    try:
        message = json.loads(line)
    except ValueError:
        return None
    return message.get("id") if isinstance(message, dict) else None


def _judge(answers: bytes, complaints: bytes) -> SelfTestResult:
    """What the server's answers amount to."""
    results: dict[object, dict[str, object]] = {}
    for line in answers.splitlines():
        try:
            message = json.loads(line)
        except ValueError:
            text = line.decode("utf-8", errors="replace")[:200]
            return SelfTestResult(problem=f"Unexpected output: {text}")
        if isinstance(message, dict):
            results[message.get("id")] = message
    for request_id in (1, 2):
        message = results.get(request_id, {})
        if "error" in message:
            return SelfTestResult(problem=str(message["error"]))
        if "result" not in message:
            said = complaints.decode("utf-8", errors="replace").strip()[-500:]
            return SelfTestResult(problem=said or "The server ended without an answer")
    about = results[1]["result"]
    listed = results[2]["result"]
    assert isinstance(about, dict) and isinstance(listed, dict)
    info = about.get("serverInfo", {})
    tools = tuple(str(tool.get("name")) for tool in listed.get("tools", []))
    if not tools:
        return SelfTestResult(problem="The server offers no tools")
    return SelfTestResult(str(info.get("name", "")), str(info.get("version", "")), tools)


def main(argv: list[str] | None = None) -> int:
    """Test the command given as arguments; for package smoke tests."""
    command = sys.argv[1:] if argv is None else argv
    if not command:
        print("usage: python -m atboffice.mcp.self_test COMMAND [ARGUMENT ...]", file=sys.stderr)
        return 2
    result = run_self_test(command)
    if not result.ok:
        print(f"MCP self-test failed: {result.problem}", file=sys.stderr)
        return 1
    print(f"MCP self-test OK: {result.server} {result.version}, {len(result.tools)} tools")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
