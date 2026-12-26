# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #1069: the record of every tool call, live and on disk."""

from __future__ import annotations

import json
import os
import stat
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from atboffice.mcp import telemetry
from atboffice.mcp.server import LocalMcpServer, TokenGuard, build_server, mcp_available
from atboffice.mcp.telemetry import CallHistory, HistoryLog, McpCallRecord, summarize
from atboffice.mcp.tools import ToolSurface

requires_mcp = pytest.mark.skipif(
    not mcp_available(), reason="the optional 'mcp' dependency is not installed"
)


@pytest.fixture(autouse=True)
def log_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A history file and an in-memory history of this test's own."""
    target = tmp_path / "logs" / "history.jsonl"
    monkeypatch.setenv(telemetry.LOG_FILE_ENV, str(target))
    telemetry.reset_call_history()
    yield target
    telemetry.reset_call_history()


def _record(number: int = 0, **changes: Any) -> McpCallRecord:
    record = McpCallRecord(
        call_id=f"call-{number}",
        timestamp="2026-12-26T00:00:00.000+00:00",
        pid=1,
        transport="http",
        tool_name="list_sessions",
        status="ok",
    )
    return replace(record, **changes)


# -- redaction ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key",
    ["password", "Password", "new_password", "PASSCODE", "token", "client_secret", "Authorization"],
)
def test_a_credential_is_replaced_whatever_the_key_is_called(key: str) -> None:
    assert summarize({key: "hunter2", "other": 1}) == {key: "***", "other": 1}


def test_credentials_are_found_at_any_depth() -> None:
    value = {"params": {"items": [{"auth": {"token": ["a", "b"]}}]}, "password": {"a": "b"}}
    assert "hunter" not in json.dumps(summarize({"x": [{"password": "hunter2"}]}))
    assert summarize(value) == {
        "params": {"items": [{"auth": {"token": "***"}}]},
        "password": "***",
    }


def test_pictures_and_bytes_become_their_size() -> None:
    import base64

    encoded = base64.b64encode(bytes(3000)).decode()
    assert summarize({"png_base64": encoded}) == {"png_base64": "<3000 bytes, base64>"}
    assert summarize(b"12345") == "<5 bytes>"


def test_long_values_are_cut_and_say_so() -> None:
    text = summarize("字 " * 1000)
    assert text.startswith("字 字") and text.endswith("<4000 bytes>")
    assert len(text) < 400
    cells = summarize({"values": list(range(1000))})["values"]
    assert cells[:3] == [0, 1, 2] and cells[-1] == "… 980 more"
    deep: Any = "end"
    for _ in range(50):
        deep = {"a": deep}
    assert len(json.dumps(summarize(deep))) < 200
    # Plain JSON whatever goes in.
    json.dumps(summarize({1: Path("x"), "s": {2, 3}, "n": None}))


# -- the calls in memory ------------------------------------------------------------------


def test_a_call_is_seen_starting_and_ending() -> None:
    history = CallHistory()
    seen: list[McpCallRecord] = []
    stop = history.add_observer(seen.append)
    payload = {"ok": True, "session": {"session_id": "s", "name": "a.docx", "revision": 0}}
    assert history.call("open_document", {"path": "/x/a.docx"}, lambda: payload) is payload

    assert [r.status for r in seen] == ["running", "ok"]
    assert seen[0].call_id == seen[1].call_id
    assert seen[0].document_name == "a.docx"
    assert seen[1].session_id == "s"
    assert seen[1].duration_ms is not None
    assert history.records == [seen[1]]

    stop()
    history.call("list_sessions", {}, lambda: {"ok": True})
    assert len(seen) == 2


def test_a_failure_keeps_its_code_and_message() -> None:
    history = CallHistory()
    error = {"code": "no_session", "message": "No open session 'x'"}
    history.call("undo", {"session_id": "x"}, lambda: {"ok": False, "error": error})
    record = history.records[0]
    assert (record.status, record.error_code) == ("error", "no_session")
    assert record.error_message == "No open session 'x'"


def test_only_the_latest_calls_stay_in_memory() -> None:
    history = CallHistory(size=3)
    for number in range(5):
        history.call(f"tool-{number}", {}, lambda: {"ok": True})
    assert [r.tool_name for r in history.records] == ["tool-2", "tool-3", "tool-4"]


def test_an_observer_that_fails_does_not_stop_the_call(caplog: pytest.LogCaptureFixture) -> None:
    history = CallHistory()
    history.add_observer(lambda record: 1 / 0)
    assert history.call("list_sessions", {}, lambda: {"ok": True}) == {"ok": True}
    assert "observer failed" in caplog.text


def test_calls_from_many_threads_are_all_kept(log_file: Path) -> None:
    history = CallHistory()

    def work() -> None:
        for _ in range(20):
            history.call("list_sessions", {}, lambda: {"ok": True})

    threads = [threading.Thread(target=work) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(history.records) == 100
    assert all(record.status == "ok" for record in history.records)
    assert len(history.log.read()) == 100


# -- the file --------------------------------------------------------------------------------


def test_records_survive_the_round_trip(log_file: Path) -> None:
    log = HistoryLog()
    written = [_record(n, params_summary={"text": "由助手"}) for n in range(3)]
    for record in written:
        log.append(record)
    assert log.read() == written
    assert log.read(limit=1) == written[-1:]


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_only_the_owner_can_read_the_history(log_file: Path) -> None:
    HistoryLog(max_bytes=10).append(_record(0))
    HistoryLog(max_bytes=10).append(_record(1))
    files = sorted(log_file.parent.iterdir())
    assert [f.name for f in files] == ["history.jsonl", "history.jsonl.1"]
    assert all(stat.S_IMODE(f.stat().st_mode) == 0o600 for f in files)


def test_a_full_log_is_moved_aside_and_two_backups_are_kept(log_file: Path) -> None:
    size = len(json.dumps(_record(0).__dict__)) + 40
    log = HistoryLog(max_bytes=size * 2)
    for number in range(20):
        log.append(_record(number))
    names = sorted(f.name for f in log_file.parent.iterdir())
    assert names == ["history.jsonl", "history.jsonl.1", "history.jsonl.2"]
    kept = [record.call_id for record in log.read()]
    assert kept[-1] == "call-19"
    assert kept == [f"call-{n}" for n in range(20 - len(kept), 20)]


def test_a_rotation_in_another_process_is_left_alone(log_file: Path) -> None:
    log = HistoryLog(max_bytes=10)
    log.append(_record(0))
    guard = log_file.with_name("history.jsonl.lock")
    guard.write_text("")
    log.append(_record(1))
    assert not log_file.with_name("history.jsonl.1").exists()
    assert [r.call_id for r in log.read()] == ["call-0", "call-1"]
    # A guard nobody holds any more does not stop rotation for good.
    os.utime(guard, (time.time() - 60, time.time() - 60))
    log.append(_record(2))
    log.append(_record(3))
    assert log_file.with_name("history.jsonl.1").exists()


def test_damaged_lines_are_skipped(log_file: Path) -> None:
    log = HistoryLog()
    log.append(_record(0))
    with log_file.open("ab") as handle:
        handle.write(b'{"call_id": "half\n[]\n{}\n\xff\xfe\n')
        newer = {**_record(1).__dict__, "a_field_of_a_later_version": 1}
        handle.write(json.dumps(newer).encode() + b"\n")
    assert [r.call_id for r in log.read()] == ["call-0", "call-1"]


def test_a_log_that_cannot_be_written_never_fails_the_call(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def full(*args: Any) -> int:
        raise OSError("No space left on device")

    monkeypatch.setattr("atboffice.mcp.telemetry.os.write", full)
    history = CallHistory()
    for _ in range(3):
        assert history.call("list_sessions", {}, lambda: {"ok": True}) == {"ok": True}
    assert caplog.text.count("Could not write the MCP history") == 1


# -- how the agent got here ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, "http"),
        (b"stdio-bridge", "stdio-bridge"),
        (b"HTTP", "http"),
        (b"headless-stdio", "http"),
        (b"<script>", "http"),
    ],
)
def test_the_transport_comes_from_a_short_list(header: bytes | None, expected: str) -> None:
    """What a client writes in a header must not end up in the history as it is."""
    import anyio

    server = LocalMcpServer()
    server._token = "the-token"
    seen: list[str] = []

    async def app(scope: Any, receive: Any, send: Any) -> None:
        seen.append(telemetry.current_transport.get())

    async def nothing(*args: Any) -> Any:
        return None

    headers = [(b"authorization", b"Bearer the-token")]
    if header is not None:
        headers.append((b"x-atboffice-transport", header))
    anyio.run(TokenGuard(app, server), {"type": "http", "headers": headers}, nothing, nothing)
    assert seen == [expected]


# -- through the real server -----------------------------------------------------------------------


@requires_mcp
def test_every_call_through_the_server_is_recorded(surface: ToolSurface, workbook: Path) -> None:
    import anyio

    server = build_server(surface)

    def call(tool: str, /, **arguments: Any) -> None:
        anyio.run(server.call_tool, tool, arguments)

    call("open_document", path=str(workbook), password="hunter2")
    session_id = surface.sessions.sessions[0].session_id
    cell = {"row": 0, "column": 1, "value": "x"}
    call("execute_command", session_id=session_id, name="ledger.cell.set_value", params=cell)
    call(
        "execute_command",
        session_id=session_id,
        name="ledger.read.cell",
        params={"row": 0, "column": 1},
    )
    call("execute_command", session_id=session_id, name="ledger.nope")

    opened, edited, read, unknown = telemetry.get_call_history().records
    assert opened.params_summary["password"] == "***"
    assert opened.document_name == "book.xlsx"
    assert (edited.command_name, edited.document_name) == ("ledger.cell.set_value", "book.xlsx")
    assert (edited.revision_before, edited.revision_after, edited.undoable) == (0, 1, True)
    assert (read.revision_before, read.revision_after, read.undoable) == (1, 1, False)
    assert (unknown.status, unknown.error_code) == ("error", "unknown_command")
    assert unknown.undoable is False
    # The same calls, credentials removed, are on disk.
    assert [r.call_id for r in HistoryLog().read()] == [
        r.call_id for r in (opened, edited, read, unknown)
    ]
    assert "hunter2" not in telemetry.log_file_path().read_text(encoding="utf-8")
