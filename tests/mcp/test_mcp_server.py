# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The generic MCP tool surface, and the two transports that expose it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from atboffice.control.session import SessionManager
from atboffice.mcp.server import (
    DEFAULT_PORT,
    LOCALHOST,
    SERVER_NAME,
    LocalMcpServer,
    LocalServerStatus,
    TokenGuard,
    build_server,
    get_local_server,
    mcp_available,
    reset_local_server,
    tool_definitions,
)
from atboffice.mcp.tools import (
    ERROR_INVALID_PARAMS,
    ERROR_NO_SESSION,
    ERROR_PASSWORD_REQUIRED,
    ERROR_UNKNOWN_COMMAND,
    ERROR_UNSUPPORTED,
    TOOL_NAMES,
    ToolSurface,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

requires_mcp = pytest.mark.skipif(
    not mcp_available(), reason="the optional 'mcp' dependency is not installed"
)


def _open(surface: ToolSurface, workbook: Path) -> str:
    """Open the workbook and return its session id."""
    result = surface.open_document(str(workbook))
    assert result["ok"] is True, result
    return str(result["session"]["session_id"])


# -- packaging -----------------------------------------------------------------


def test_mcp_is_an_optional_dependency_with_a_console_script() -> None:
    """Installing the suite must not drag in an agent SDK nobody asked for."""
    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = pyproject["project"]["optional-dependencies"]
    assert any(dep.startswith("mcp") for dep in extras["mcp"])
    assert all(not dep.startswith("mcp") for dep in pyproject["project"]["dependencies"])
    scripts = pyproject["project"]["scripts"]
    assert scripts["atboffice-mcp"] == "atboffice.mcp.server:main"


def test_the_mcp_package_imports_without_the_sdk() -> None:
    """CI runs without the extra, so nothing may import ``mcp`` at module level."""
    for module in ("atboffice.mcp", "atboffice.mcp.tools", "atboffice.mcp.server"):
        source = Path(__import__(module, fromlist=["__file__"]).__file__ or "").read_text(
            encoding="utf-8"
        )
        top_level = [
            line for line in source.splitlines() if line.startswith(("import mcp", "from mcp"))
        ]
        assert top_level == [], f"{module} imports the SDK at module level: {top_level}"


# -- the tool surface -----------------------------------------------------------


def test_every_advertised_tool_exists_on_the_surface(surface: ToolSurface) -> None:
    """The documented list and the implementation cannot drift apart."""
    for name in TOOL_NAMES:
        assert callable(getattr(surface, name)), name


def test_list_sessions_is_empty_before_anything_is_open(surface: ToolSurface) -> None:
    """An agent's first call tells it there is nothing open."""
    assert surface.list_sessions() == {"ok": True, "sessions": []}


def test_open_document_describes_the_session(surface: ToolSurface, workbook: Path) -> None:
    """What comes back is everything the agent needs to go on."""
    result = surface.open_document(str(workbook))
    assert result["ok"] is True
    session = result["session"]
    assert session["kind"] == "spreadsheet"
    assert session["name"] == "book.xlsx"
    assert session["revision"] == 0
    assert session["dirty"] is False
    assert session["has_window"] is False
    assert session["can_undo"] is False
    assert Path(session["path"]) == workbook.resolve()


def test_open_document_twice_returns_the_same_session(surface: ToolSurface, workbook: Path) -> None:
    """One document, one session, however many times it is asked for."""
    first = _open(surface, workbook)
    second = _open(surface, workbook)
    assert first == second
    assert len(surface.list_sessions()["sessions"]) == 1


def test_open_document_reports_a_missing_file(surface: ToolSurface) -> None:
    """A typo is an error code, not a crash."""
    result = surface.open_document("/nonexistent/book.xlsx")
    assert result["ok"] is False
    assert result["error"]["code"] == ERROR_UNSUPPORTED


def test_open_document_reports_an_unsupported_format(surface: ToolSurface, tmp_path: Path) -> None:
    """Nothing opens a .zip."""
    target = tmp_path / "archive.zip"
    target.write_bytes(b"PK\x03\x04")
    assert surface.open_document(str(target))["error"]["code"] == ERROR_UNSUPPORTED


def test_open_document_asks_for_a_password_rather_than_failing_obscurely(
    surface: ToolSurface, workbook: Path, tmp_path: Path
) -> None:
    """A protected document tells the agent exactly what is missing."""
    from atboffice.vfs.crypto import encrypt_package

    target = tmp_path / "secret.xlsx"
    target.write_bytes(encrypt_package(workbook.read_bytes(), passcode="hunter2"))

    refused = surface.open_document(str(target))
    assert refused["error"]["code"] == ERROR_PASSWORD_REQUIRED

    wrong = surface.open_document(str(target), password="nope")
    assert wrong["error"]["code"] == ERROR_PASSWORD_REQUIRED

    opened = surface.open_document(str(target), password="hunter2")
    assert opened["ok"] is True


def test_list_commands_narrows_to_a_session_kind(surface: ToolSurface, workbook: Path) -> None:
    """An agent should not read schemas for another editor's commands."""
    session_id = _open(surface, workbook)
    result = surface.list_commands(session_id=session_id)
    assert result["kind"] == "spreadsheet"
    assert result["commands"] == ["ledger.cell.set_value", "ledger.read.cell"]
    assert "quire.format.bold" in surface.list_commands()["commands"]
    assert surface.list_commands(session_id="nope")["error"]["code"] == ERROR_NO_SESSION


def test_describe_command_returns_a_usable_schema(surface: ToolSurface) -> None:
    """``describe_command`` is the whole contract of a command."""
    result = surface.describe_command("ledger.cell.set_value")
    assert result["ok"] is True
    command = result["command"]
    assert command["kind"] == "spreadsheet"
    assert command["read_only"] is False
    schema = command["params_schema"]
    assert sorted(schema["required"]) == ["column", "row", "value"]
    assert schema["properties"]["row"] == {"type": "integer"}
    assert schema["additionalProperties"] is False


def test_describe_command_reports_an_unknown_name(surface: ToolSurface) -> None:
    """An agent asking for a command that does not exist is told so."""
    result = surface.describe_command("ledger.cell.nope")
    assert result["error"]["code"] == ERROR_UNKNOWN_COMMAND


def test_execute_command_edits_the_document_and_reports_the_revision(
    surface: ToolSurface, workbook: Path
) -> None:
    """The core of the whole epic: an agent edit goes through the command bus."""
    session_id = _open(surface, workbook)
    result = surface.execute_command(
        session_id, "ledger.cell.set_value", {"row": 0, "column": 1, "value": "world"}
    )
    assert result["ok"] is True
    assert result["revision"] == 1
    assert result["data"] == {"written": "world", "previous": None}
    assert result["session"]["dirty"] is True
    assert result["session"]["can_undo"] is True


def test_execute_command_reads_back_what_it_wrote(surface: ToolSurface, workbook: Path) -> None:
    """A read command returns a value without touching the revision."""
    session_id = _open(surface, workbook)
    surface.execute_command(
        session_id, "ledger.cell.set_value", {"row": 2, "column": 0, "value": "read me"}
    )
    read = surface.execute_command(session_id, "ledger.read.cell", {"row": 2, "column": 0})
    assert read["ok"] is True
    assert read["data"] == "read me"
    assert read["revision"] == 1


def test_execute_command_rejects_a_stale_revision(surface: ToolSurface, workbook: Path) -> None:
    """An agent working from an old read is told, not obeyed."""
    session_id = _open(surface, workbook)
    params = {"row": 0, "column": 1, "value": "first"}
    surface.execute_command(session_id, "ledger.cell.set_value", params)
    stale = surface.execute_command(
        session_id,
        "ledger.cell.set_value",
        {"row": 0, "column": 1, "value": "second"},
        expected_revision=0,
    )
    assert stale["ok"] is False
    assert stale["error"]["code"] == "stale_revision"
    assert stale["error"]["current_revision"] == 1
    assert stale["session"]["revision"] == 1


def test_execute_command_reports_invalid_params(surface: ToolSurface, workbook: Path) -> None:
    """Every problem at once, each named."""
    session_id = _open(surface, workbook)
    result = surface.execute_command(session_id, "ledger.cell.set_value", {"row": "one"})
    assert result["error"]["code"] == ERROR_INVALID_PARAMS
    assert len(result["error"]["detail"]["errors"]) == 3


def test_undo_and_redo_move_an_agents_edit(surface: ToolSurface, workbook: Path) -> None:
    """An agent can take back what it did."""
    session_id = _open(surface, workbook)
    surface.execute_command(
        session_id, "ledger.cell.set_value", {"row": 0, "column": 1, "value": "oops"}
    )
    assert (
        surface.execute_command(session_id, "ledger.read.cell", {"row": 0, "column": 1})["data"]
        == "oops"
    )

    undone = surface.undo(session_id)
    assert undone["ok"] is True
    assert undone["data"] == {"steps": 1}
    assert (
        surface.execute_command(session_id, "ledger.read.cell", {"row": 0, "column": 1})["data"]
        is None
    )

    surface.redo(session_id)
    assert (
        surface.execute_command(session_id, "ledger.read.cell", {"row": 0, "column": 1})["data"]
        == "oops"
    )


def test_history_lists_what_can_be_undone(surface: ToolSurface, workbook: Path) -> None:
    """An agent can see the steps before moving them."""
    session_id = _open(surface, workbook)
    surface.execute_command(
        session_id, "ledger.cell.set_value", {"row": 0, "column": 1, "value": "x"}
    )
    history = surface.history(session_id)
    assert history["ok"] is True
    assert len(history["undo"]) == 1
    assert history["redo"] == []
    assert surface.history("nope")["error"]["code"] == ERROR_NO_SESSION


def test_undo_refuses_a_nonsense_step_count(surface: ToolSurface, workbook: Path) -> None:
    """Zero or negative steps is a mistake worth naming."""
    session_id = _open(surface, workbook)
    for steps in (0, -1, True):
        assert surface.undo(session_id, steps)["error"]["code"] == ERROR_INVALID_PARAMS


def test_save_document_writes_the_file(surface: ToolSurface, workbook: Path) -> None:
    """The agent's edits reach the disk."""
    from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

    session_id = _open(surface, workbook)
    surface.execute_command(
        session_id, "ledger.cell.set_value", {"row": 0, "column": 1, "value": "saved"}
    )
    result = surface.save_document(session_id)
    assert result["ok"] is True
    assert Path(result["path"]) == workbook.resolve()
    assert result["session"]["dirty"] is False
    assert read_xlsx(workbook).sheets[0].get_cell_value(0, 1) == "saved"


def test_save_document_can_write_a_copy(
    surface: ToolSurface, workbook: Path, tmp_path: Path
) -> None:
    """Save As, for an agent."""
    session_id = _open(surface, workbook)
    other = tmp_path / "copy.xlsx"
    assert surface.save_document(session_id, path=str(other))["ok"] is True
    assert other.is_file()


def test_save_document_reports_an_unknown_session(surface: ToolSurface) -> None:
    """Same typed error everywhere."""
    assert surface.save_document("nope")["error"]["code"] == ERROR_NO_SESSION


def test_a_read_only_document_is_not_saved_over(
    surface: ToolSurface, workbook: Path, tmp_path: Path
) -> None:
    """Read-only means read-only, unless the agent names another path."""
    opened = surface.open_document(str(workbook), read_only=True)
    session_id = opened["session"]["session_id"]
    refused = surface.save_document(session_id)
    assert refused["error"]["code"] == ERROR_INVALID_PARAMS
    assert surface.save_document(session_id, path=str(tmp_path / "copy.xlsx"))["ok"] is True


def test_close_document_keeps_unsaved_work_unless_told_otherwise(
    surface: ToolSurface, workbook: Path
) -> None:
    """An agent must not be able to throw away the person's changes by accident."""
    session_id = _open(surface, workbook)
    surface.execute_command(
        session_id, "ledger.cell.set_value", {"row": 0, "column": 1, "value": "unsaved"}
    )
    refused = surface.close_document(session_id)
    assert refused["error"]["code"] == ERROR_INVALID_PARAMS
    assert len(surface.list_sessions()["sessions"]) == 1

    assert surface.close_document(session_id, discard=True)["ok"] is True
    assert surface.list_sessions()["sessions"] == []


def test_close_document_after_saving_needs_no_discard(surface: ToolSurface, workbook: Path) -> None:
    """A saved document closes cleanly."""
    session_id = _open(surface, workbook)
    surface.execute_command(
        session_id, "ledger.cell.set_value", {"row": 0, "column": 1, "value": "x"}
    )
    surface.save_document(session_id)
    assert surface.close_document(session_id)["ok"] is True


def test_close_document_reports_an_unknown_session(surface: ToolSurface) -> None:
    """Closing twice is an error code, not an exception."""
    assert surface.close_document("nope")["error"]["code"] == ERROR_NO_SESSION


def test_show_document_reports_no_gui_when_headless(
    surface: ToolSurface, workbook: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An agent talking to ``atboffice-mcp`` cannot open a window."""
    monkeypatch.setattr("atboffice.mcp.windows.gui_is_available", lambda: False)
    session_id = _open(surface, workbook)
    result = surface.show_document(session_id)
    assert result["ok"] is False
    assert result["error"]["code"] == "no_gui"
    assert surface.show_document("nope")["error"]["code"] == ERROR_NO_SESSION


def test_the_surface_falls_back_to_the_process_wide_bus() -> None:
    """A surface built with no arguments uses the shared registry."""
    from atboffice.control.commands import get_command_bus, reset_command_bus

    try:
        assert ToolSurface().bus is get_command_bus()
        assert ToolSurface().sessions is get_command_bus().sessions
    finally:
        reset_command_bus()


# -- the advertised tool list ------------------------------------------------------


def test_tool_definitions_cover_the_whole_surface(surface: ToolSurface) -> None:
    """Both transports advertise exactly the documented tools, each with prose."""
    definitions = tool_definitions(surface)
    assert [d.name for d in definitions] == list(TOOL_NAMES)
    for definition in definitions:
        assert definition.summary.strip()
        assert callable(definition.call)


def test_the_tool_surface_is_generic_rather_than_one_tool_per_command(
    surface: ToolSurface,
) -> None:
    """The whole point: an agent's context holds a handful of schemas, not hundreds."""
    names = {d.name for d in tool_definitions(surface)}
    assert "execute_command" in names
    assert not any(name.startswith("ledger.") for name in names)
    assert len(names) < 20


# -- the stdio transport --------------------------------------------------------


@requires_mcp
def test_build_server_registers_every_tool(surface: ToolSurface) -> None:
    """The SDK server exposes the same set the surface does."""
    import anyio

    server = build_server(surface)
    tools = anyio.run(server.list_tools)
    assert {tool.name for tool in tools} == set(TOOL_NAMES)
    assert server.name == SERVER_NAME


@requires_mcp
def test_the_sdk_derives_schemas_from_the_tool_signatures(surface: ToolSurface) -> None:
    """An agent sees real parameter names, not ``**kwargs``."""
    import anyio

    server = build_server(surface)
    tools = {tool.name: tool for tool in anyio.run(server.list_tools)}
    tool = tools["execute_command"]
    # mcp 2.x renamed inputSchema to input_schema.
    schema = getattr(tool, "input_schema", None) or tool.inputSchema
    assert "session_id" in schema["properties"]
    assert "name" in schema["properties"]
    assert "self" not in schema["properties"]


@requires_mcp
def test_calling_a_tool_through_the_server_edits_the_document(
    surface: ToolSurface, workbook: Path
) -> None:
    """End to end through the SDK: open, edit, read back, undo, save."""
    import anyio

    server = build_server(surface)

    def payload(raw: Any) -> dict[str, Any]:
        """The JSON a tool returned, whichever shape the SDK wrapped it in."""
        # mcp 2.x answers with a CallToolResult; 1.x with content blocks or a tuple.
        structured = getattr(raw, "structured_content", None)
        if isinstance(structured, dict):
            result = structured.get("result", structured)
            if isinstance(result, dict):
                return result
        content = getattr(raw, "content", None)
        if content is not None:
            raw = content
        if isinstance(raw, tuple):
            raw = raw[0]
        if isinstance(raw, dict):
            return raw
        for block in raw:
            text = getattr(block, "text", None)
            if text:
                return dict(json.loads(text))
        raise AssertionError(f"No JSON payload in {raw!r}")

    opened = payload(anyio.run(server.call_tool, "open_document", {"path": str(workbook)}))
    session_id = opened["session"]["session_id"]

    listed = payload(anyio.run(server.call_tool, "list_commands", {"session_id": session_id}))
    assert "ledger.cell.set_value" in listed["commands"]

    described = payload(
        anyio.run(server.call_tool, "describe_command", {"name": "ledger.cell.set_value"})
    )
    assert described["command"]["params_schema"]["type"] == "object"

    edited = payload(
        anyio.run(
            server.call_tool,
            "execute_command",
            {
                "session_id": session_id,
                "name": "ledger.cell.set_value",
                "params": {"row": 5, "column": 5, "value": "via mcp"},
            },
        )
    )
    assert edited["ok"] is True
    assert edited["revision"] == 1

    read = payload(
        anyio.run(
            server.call_tool,
            "execute_command",
            {
                "session_id": session_id,
                "name": "ledger.read.cell",
                "params": {"row": 5, "column": 5},
            },
        )
    )
    assert read["data"] == "via mcp"

    assert payload(anyio.run(server.call_tool, "undo", {"session_id": session_id}))["ok"] is True
    saved = payload(anyio.run(server.call_tool, "save_document", {"session_id": session_id}))
    assert saved["ok"] is True

    from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx

    assert read_xlsx(workbook).sheets[0].get_cell_value(5, 5) is None


@requires_mcp
def test_a_tool_called_with_a_wrong_argument_name_reports_invalid_params(
    surface: ToolSurface,
) -> None:
    """An agent's mistake comes back as an error, not a server crash."""
    import anyio

    server = build_server(surface)
    with pytest.raises(Exception) as excinfo:
        anyio.run(server.call_tool, "describe_command", {"nmae": "ledger.cell.set_value"})
    # The SDK validates against the schema before the tool runs.
    assert "nmae" in str(excinfo.value) or "name" in str(excinfo.value)


@requires_mcp
def test_a_tool_whose_body_raises_is_reported_not_propagated(
    surface: ToolSurface, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bug inside a tool becomes an error payload, logged with its traceback."""
    from atboffice.mcp.server import ToolDefinition, _register_tool

    class _Server:
        def __init__(self) -> None:
            self.tools: dict[str, Any] = {}

        def add_tool(self, fn: Any, name: str = "", description: str = "") -> None:
            self.tools[name] = fn

    def boom() -> dict[str, Any]:
        raise ZeroDivisionError("division by zero")

    server = _Server()
    _register_tool(server, ToolDefinition("list_sessions", "summary", boom))
    import anyio

    result = anyio.run(server.tools["list_sessions"])
    assert result == {
        "ok": False,
        "error": {"code": "failed", "message": "division by zero"},
    }


def test_the_console_script_reports_a_missing_sdk_clearly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without the extra, ``atboffice-mcp`` says how to install it."""
    from atboffice.mcp import server as server_module

    def missing() -> Any:
        raise server_module.McpUnavailableError()

    monkeypatch.setattr(server_module, "_load_server_class", missing)
    assert server_module.main([]) == 2
    assert "atboffice[mcp]" in capsys.readouterr().err


@requires_mcp
def test_the_installed_console_script_starts_and_speaks_the_protocol(
    workbook: Path,
) -> None:
    """``atboffice-mcp`` really runs as a subprocess and answers initialize."""
    env = dict(os.environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(REPO_ROOT / "src")

    request = (
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "atboffice-tests", "version": "1.0"},
                },
            }
        )
        + "\n"
    )
    initialized = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n"
    result = subprocess.run(
        [sys.executable, "-m", "atboffice.mcp.server"],
        input=request + initialized,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
        check=False,
    )
    assert '"serverInfo"' in result.stdout, result.stderr
    assert SERVER_NAME in result.stdout


# -- the in-app localhost transport ------------------------------------------------


def test_the_in_app_server_is_off_until_it_is_started() -> None:
    """Nothing listens unless the person turns it on."""
    try:
        server = get_local_server()
        assert server.running is False
        assert server.token == ""
        status = server.status()
        assert status.running is False
        assert status.url == ""
        assert status.agents_connected == 0
    finally:
        reset_local_server()


def test_the_in_app_server_binds_loopback_only() -> None:
    """A non-loopback bind would expose the person's documents to the network."""
    assert LOCALHOST == "127.0.0.1"
    assert LocalMcpServer().host == LOCALHOST
    assert LocalMcpServer().port == DEFAULT_PORT
    with pytest.raises(ValueError, match="127.0.0.1 only"):
        LocalMcpServer(host="0.0.0.0")


def test_the_status_describes_the_endpoint_for_the_options_dialog() -> None:
    """The person copies this URL and token into their agent."""
    status = LocalServerStatus(running=True, host=LOCALHOST, port=7345, token="abc")
    assert status.url == "http://127.0.0.1:7345/mcp"


def test_status_listeners_are_told_when_an_agent_connects() -> None:
    """The status bar shows that an agent is editing."""
    server = LocalMcpServer()
    seen: list[LocalServerStatus] = []
    stop = server.add_status_listener(seen.append)

    server.agent_connected()
    assert seen[-1].agents_connected == 1
    server.agent_connected()
    assert seen[-1].agents_connected == 2
    server.agent_disconnected()
    assert seen[-1].agents_connected == 1

    stop()
    server.agent_disconnected()
    assert len(seen) == 3
    assert server.status().agents_connected == 0


def test_a_failing_status_listener_is_logged_and_the_rest_still_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A broken indicator must not stop the server from tracking agents."""
    server = LocalMcpServer()
    server.add_status_listener(lambda status: (_ for _ in ()).throw(RuntimeError("broken")))
    seen: list[LocalServerStatus] = []
    server.add_status_listener(seen.append)
    server.agent_connected()
    assert len(seen) == 1
    assert "status listener failed" in caplog.text


def test_the_agent_count_never_goes_negative() -> None:
    """A disconnect without a connect must not corrupt the indicator."""
    server = LocalMcpServer()
    server.agent_disconnected()
    assert server.status().agents_connected == 0


class _FakeApp:
    """An ASGI app that records whether it was reached."""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        self.calls += 1
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})


def _run_guard(guard: TokenGuard, headers: list[tuple[bytes, bytes]]) -> int:
    """Drive the middleware once and return the HTTP status it sent."""
    import anyio

    statuses: list[int] = []

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            statuses.append(int(message["status"]))

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    anyio.run(guard, {"type": "http", "headers": headers}, receive, send)
    return statuses[0]


def test_a_request_without_the_token_is_refused() -> None:
    """Any other local process must not reach the person's open documents."""
    server = LocalMcpServer()
    server._token = "the-token"
    app = _FakeApp()
    guard = TokenGuard(app, server)

    assert _run_guard(guard, []) == 401
    assert _run_guard(guard, [(b"authorization", b"Bearer wrong")]) == 401
    assert _run_guard(guard, [(b"authorization", b"Basic the-token")]) == 401
    assert app.calls == 0


def test_a_request_with_the_token_reaches_the_server_and_counts_as_an_agent() -> None:
    """The right token gets through, and the status bar lights up."""
    server = LocalMcpServer()
    server._token = "the-token"
    app = _FakeApp()
    guard = TokenGuard(app, server)
    seen: list[LocalServerStatus] = []
    server.add_status_listener(seen.append)

    assert _run_guard(guard, [(b"authorization", b"Bearer the-token")]) == 200
    assert app.calls == 1
    assert [status.agents_connected for status in seen] == [1, 0]


def test_requests_are_refused_while_the_server_has_no_token() -> None:
    """A stopped server accepts nothing, token or not."""
    server = LocalMcpServer()
    guard = TokenGuard(_FakeApp(), server)
    assert _run_guard(guard, [(b"authorization", b"Bearer anything")]) == 401


def test_a_websocket_without_the_token_is_closed() -> None:
    """A transport the HTTP check does not cover must not be a way in."""
    import anyio

    server = LocalMcpServer()
    server._token = "the-token"
    app = _FakeApp()
    guard = TokenGuard(app, server)
    messages: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    async def receive() -> dict[str, Any]:
        return {"type": "websocket.connect"}

    anyio.run(guard, {"type": "websocket", "headers": []}, receive, send)

    assert messages == [{"type": "websocket.close", "code": 1008}]
    assert app.calls == 0


def test_a_websocket_with_the_token_is_let_through() -> None:
    import anyio

    server = LocalMcpServer()
    server._token = "the-token"
    app = _FakeApp()
    guard = TokenGuard(app, server)

    async def send(message: dict[str, Any]) -> None:
        return None

    async def receive() -> dict[str, Any]:
        return {"type": "websocket.connect"}

    anyio.run(
        guard,
        {"type": "websocket", "headers": [(b"authorization", b"Bearer the-token")]},
        receive,
        send,
    )

    assert app.calls == 1


def test_an_unknown_transport_is_dropped() -> None:
    """Neither passed through nor answered: nothing happens."""
    import anyio

    server = LocalMcpServer()
    server._token = "the-token"
    app = _FakeApp()
    guard = TokenGuard(app, server)
    messages: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    async def receive() -> dict[str, Any]:
        return {}

    anyio.run(guard, {"type": "something-else", "headers": []}, receive, send)

    assert messages == []
    assert app.calls == 0


def test_the_asgi_lifespan_is_not_blocked() -> None:
    """Startup and shutdown carry no request, so they pass unchecked."""
    import anyio

    server = LocalMcpServer()
    app = _FakeApp()
    guard = TokenGuard(app, server)

    async def send(message: dict[str, Any]) -> None:
        return None

    async def receive() -> dict[str, Any]:
        return {"type": "lifespan.startup"}

    anyio.run(guard, {"type": "lifespan"}, receive, send)

    assert app.calls == 1


@requires_mcp
def test_starting_the_in_app_server_generates_a_fresh_token() -> None:
    """The token is per-run and never written to disk."""
    server = LocalMcpServer(port=0)
    try:
        first = server.start().token
        assert len(first) >= 32
        server.stop()
        assert server.token == ""
        second = server.start().token
        assert second != first
    finally:
        server.stop()
        reset_local_server()


def test_the_window_attach_helper_maps_kinds_to_editors() -> None:
    """``show_document`` opens the right editor for a document kind."""
    from atboffice.core.window_manager import WindowManager
    from atboffice.mcp.windows import APP_TYPE_BY_KIND

    assert APP_TYPE_BY_KIND == WindowManager.APP_TYPE_BY_KIND


def test_show_document_refuses_a_kind_with_no_editor(
    sessions: SessionManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plugin's new document kind has no window until an editor exists."""
    from atboffice.mcp.windows import attach_window_to_session

    monkeypatch.setattr("atboffice.mcp.windows.gui_is_available", lambda: True)
    session = sessions.create(kind="pdf")
    with pytest.raises(RuntimeError, match="No editor shows"):
        attach_window_to_session(session)
