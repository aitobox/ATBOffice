# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #1065: the ``--mcp`` entry, the discovery file, and the server's lifecycle."""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from atboffice.core.settings import DEFAULT_SETTINGS, get_app_settings
from atboffice.mcp import discovery, lifecycle
from atboffice.mcp import server as server_module
from atboffice.mcp.server import LocalMcpServer, LocalServerStatus, mcp_available

requires_mcp = pytest.mark.skipif(
    not mcp_available(), reason="the optional 'mcp' dependency is not installed"
)
posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")


@pytest.fixture(autouse=True)
def runtime_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A discovery file of this test's own."""
    target = tmp_path / "state" / "mcp-runtime.json"
    monkeypatch.setenv(discovery.RUNTIME_FILE_ENV, str(target))
    return target


@pytest.fixture
def server() -> Iterator[LocalMcpServer]:
    """An in-app server on a free port, stopped afterwards."""
    instance = LocalMcpServer(port=0)
    yield instance
    instance.stop()


def _dead_pid() -> int:
    """The id of a process that has just ended."""
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait(timeout=60)
    return done.pid


# -- the discovery file ----------------------------------------------------------


def test_the_file_is_in_the_state_directory_unless_overridden(
    runtime_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert discovery.runtime_file_path() == runtime_file
    monkeypatch.delenv(discovery.RUNTIME_FILE_ENV)
    assert discovery.runtime_file_path() == Path.home() / ".atboffice" / "mcp-runtime.json"


def test_an_entry_survives_the_round_trip(runtime_file: Path) -> None:
    written = discovery.write_runtime_file(
        host="127.0.0.1", port=7345, token="secret", restrict_to_open_documents=True
    )
    assert discovery.read_runtime_file() == written
    payload = json.loads(runtime_file.read_text(encoding="utf-8"))
    assert payload["pid"] == os.getpid()
    assert payload["url"] == "http://127.0.0.1:7345/mcp"
    assert payload["restrict_to_open_documents"] is True
    assert payload["version"] and payload["started_at"]


@posix_only
def test_only_the_owner_can_read_the_token(runtime_file: Path) -> None:
    discovery.write_runtime_file(host="127.0.0.1", port=7345, token="secret")
    assert stat.S_IMODE(runtime_file.stat().st_mode) == 0o600
    assert stat.S_IMODE(runtime_file.parent.stat().st_mode) == 0o700


def test_a_failed_write_keeps_the_old_entry_and_leaves_no_scratch_file(
    runtime_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    discovery.write_runtime_file(host="127.0.0.1", port=7345, token="first")

    def full_disk(*args: Any) -> None:
        raise OSError("No space left on device")

    monkeypatch.setattr("atboffice.utils.app_state.os.replace", full_disk)
    with pytest.raises(OSError, match="No space"):
        discovery.write_runtime_file(host="127.0.0.1", port=7346, token="second")

    info = discovery.read_runtime_file()
    assert info is not None and info.token == "first"
    assert [p.name for p in runtime_file.parent.iterdir()] == [runtime_file.name]


def test_the_token_stays_out_of_the_repr() -> None:
    info = discovery.write_runtime_file(host="127.0.0.1", port=7345, token="secret")
    assert "secret" not in repr(info)


@pytest.mark.parametrize(
    "payload",
    [
        "not json",
        "[]",
        "{}",
        '{"pid": 1, "host": "example.com", "port": 80, "token": "t"}',
        '{"pid": 1, "host": "127.0.0.1", "port": 0, "token": "t"}',
        '{"pid": 1, "host": "127.0.0.1", "port": 7345, "token": ""}',
    ],
)
def test_an_entry_that_is_not_a_local_server_is_ignored(runtime_file: Path, payload: str) -> None:
    """The bearer token must never be sent anywhere but this machine."""
    runtime_file.parent.mkdir(parents=True)
    runtime_file.write_text(payload, encoding="utf-8")
    assert discovery.read_runtime_file() is None
    assert discovery.find_live_server() is None


def test_the_entry_of_a_dead_process_is_cleaned_up(runtime_file: Path) -> None:
    discovery.write_runtime_file(host="127.0.0.1", port=7345, token="secret")
    payload = json.loads(runtime_file.read_text(encoding="utf-8"))
    payload["pid"] = _dead_pid()
    runtime_file.write_text(json.dumps(payload), encoding="utf-8")

    assert discovery.find_live_server() is None
    assert not runtime_file.exists()


def test_an_entry_nobody_answers_for_is_cleaned_up(runtime_file: Path) -> None:
    """The process id was reused, or the server died and the process did not."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
    discovery.write_runtime_file(host="127.0.0.1", port=free_port, token="secret")

    assert discovery.find_live_server() is None
    assert not runtime_file.exists()


def test_a_server_too_busy_to_answer_is_still_the_one_to_use(
    runtime_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    discovery.write_runtime_file(host="127.0.0.1", port=7345, token="secret")
    monkeypatch.setattr(discovery, "probe_health", lambda info: None)
    found = discovery.find_live_server()
    assert found is not None and found.token == "secret", "two programs would edit one file"
    assert runtime_file.exists()


def test_another_process_does_not_remove_the_entry(runtime_file: Path) -> None:
    discovery.write_runtime_file(host="127.0.0.1", port=7345, token="secret")
    assert discovery.remove_runtime_file(pid=os.getpid() + 1) is False
    assert runtime_file.exists()
    assert discovery.remove_runtime_file() is True
    assert not runtime_file.exists()


# -- the server --------------------------------------------------------------------


@requires_mcp
def test_a_started_server_is_ready_and_discoverable(
    server: LocalMcpServer, runtime_file: Path
) -> None:
    status = server.start()
    assert status.running is True
    assert status.port > 0
    assert status.last_error == ""

    info = discovery.find_live_server()
    assert info is not None
    assert (info.port, info.token, info.pid) == (status.port, status.token, os.getpid())

    server.stop()
    assert server.status().running is False
    assert not runtime_file.exists()
    assert discovery.probe_health(info) is False


@requires_mcp
def test_the_health_probe_needs_the_token_and_is_not_an_agent(server: LocalMcpServer) -> None:
    server.start()
    info = discovery.read_runtime_file()
    assert info is not None
    seen: list[LocalServerStatus] = []
    server.add_status_listener(seen.append)

    assert discovery.probe_health(info) is True
    from dataclasses import replace

    assert discovery.probe_health(replace(info, token="wrong")) is False
    assert seen == []


@requires_mcp
def test_a_port_in_use_is_reported_not_raised(runtime_file: Path) -> None:
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen(1)
        server = LocalMcpServer(port=holder.getsockname()[1])
        seen: list[LocalServerStatus] = []
        server.add_status_listener(seen.append)
        status = server.start()

    assert status.running is False
    assert status.last_error
    assert seen[-1].last_error == status.last_error
    assert not runtime_file.exists()

    # The port is free again, and the old complaint goes away.
    try:
        retried = server.start()
        assert retried.running is True
        assert retried.last_error == ""
    finally:
        server.stop()


@requires_mcp
def test_a_server_that_fails_while_starting_says_why(
    server: LocalMcpServer, monkeypatch: pytest.MonkeyPatch, runtime_file: Path
) -> None:
    class Broken:
        started = False
        should_exit = False

        def run(self, sockets: Any) -> None:
            raise RuntimeError("no event loop today")

    monkeypatch.setattr(server, "_make_uvicorn", lambda app: Broken())
    status = server.start()
    assert status.running is False
    assert status.last_error == "no event loop today"
    assert not runtime_file.exists()


@requires_mcp
def test_the_restriction_is_published_while_running(server: LocalMcpServer) -> None:
    server.start()
    server.set_restrict_to_open_documents(True)
    info = discovery.read_runtime_file()
    assert info is not None and info.restrict_to_open_documents is True
    assert server.status().restrict_to_open_documents is True


@requires_mcp
def test_an_unwritable_discovery_file_does_not_stop_the_server(
    server: LocalMcpServer, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A client given the URL and token by hand still works."""

    def refuse(**kwargs: Any) -> None:
        raise PermissionError("read-only file system")

    monkeypatch.setattr(discovery, "write_runtime_file", refuse)
    assert server.start().running is True
    assert "discovery file" in caplog.text


# -- starting with the application, stopping with it ---------------------------------


class _FakeServer:
    """Records what the lifecycle asks of the in-app server."""

    def __init__(self) -> None:
        self.calls: list[Any] = []

    def set_restrict_to_open_documents(self, restrict: bool) -> None:
        self.calls.append(("restrict", restrict))

    def start(self) -> None:
        self.calls.append("start")

    def stop(self) -> None:
        self.calls.append("stop")


@pytest.fixture
def fake_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[_FakeServer]:
    fake = _FakeServer()

    def get(*, port: int | None = None) -> _FakeServer:
        fake.calls.append(("port", port))
        return fake

    monkeypatch.setattr(server_module, "get_local_server", get)
    monkeypatch.setattr(server_module, "current_local_server", lambda: fake)
    monkeypatch.setattr(server_module, "mcp_available", lambda: True)
    settings = get_app_settings()
    yield fake
    for key in ("enable_local_server", "port", "restrict_to_open_documents"):
        settings.set_value(f"mcp/{key}", DEFAULT_SETTINGS[f"mcp/{key}"])


def test_nothing_listens_and_agents_are_unrestricted_by_default() -> None:
    assert DEFAULT_SETTINGS["mcp/enable_local_server"] is False
    assert DEFAULT_SETTINGS["mcp/restrict_to_open_documents"] is False


def test_a_server_that_was_never_enabled_does_not_start(fake_server: _FakeServer) -> None:
    assert lifecycle.auto_start() is False
    assert fake_server.calls == []


def test_an_enabled_server_comes_back_with_the_application(fake_server: _FakeServer) -> None:
    settings = get_app_settings()
    settings.set_value("mcp/enable_local_server", True)
    settings.set_value("mcp/port", 7399)
    settings.set_value("mcp/restrict_to_open_documents", True)

    assert lifecycle.auto_start() is True
    lifecycle.shut_down()  # Waits for the start, so the order is certain.
    assert fake_server.calls == [("port", 7399), ("restrict", True), "start", "stop"]


def test_the_mac_app_store_build_never_starts_one(
    fake_server: _FakeServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    get_app_settings().set_value("mcp/enable_local_server", True)
    monkeypatch.setattr("atboffice.core.distribution.is_mas_build", lambda: True)
    assert lifecycle.auto_start() is False
    assert fake_server.calls == []


@requires_mcp
def test_quitting_the_application_stops_the_server(runtime_file: Path, qapp: Any) -> None:
    """``aboutToQuit`` is connected, whoever started the server."""
    server_module.reset_local_server()
    server = server_module.get_local_server(port=0)
    server.port = 0
    try:
        server.start()
        assert runtime_file.exists()
        qapp.aboutToQuit.emit()
        assert server.running is False
        assert not runtime_file.exists()
    finally:
        server_module.reset_local_server()


# -- the command line ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["atboffice", "--mcp"], []),
        (["atboffice", "--mcp", "--headless", "a.docx"], ["--headless", "a.docx"]),
        (["--mcp", "--log-level", "DEBUG"], ["--log-level", "DEBUG"]),
        (["a.docx", "--mcp"], ["a.docx"]),
    ],
)
def test_mcp_is_dispatched_before_any_application_exists(
    argv: list[str], expected: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from atboffice.__main__ import main

    def no_gui(*args: Any) -> None:
        raise AssertionError("the GUI application was created")

    received: list[list[str]] = []

    def run(args: list[str]) -> int:
        received.append(args)
        return 7

    monkeypatch.setattr("atboffice.core.app.create_application", no_gui)
    monkeypatch.setattr("atboffice.mcp.cli.run_mcp_cli", run)
    assert main(argv) == 7
    assert received == [expected]


def test_an_editor_subcommand_still_opens_its_window() -> None:
    from atboffice.__main__ import wants_mcp

    assert wants_mcp(["quire", "--mcp"]) is False
    assert wants_mcp([]) is False
    assert wants_mcp(["report.docx"]) is False


def test_both_commands_share_one_entry_point(monkeypatch: pytest.MonkeyPatch) -> None:
    received: list[Any] = []

    def run(argv: Any, *, prog: str) -> int:
        received.append((argv, prog))
        return 0

    monkeypatch.setattr("atboffice.mcp.cli.run_mcp_cli", run)
    assert server_module.main(["--headless"]) == 0
    assert received == [(["--headless"], "atboffice-mcp")]


@requires_mcp
def test_atboffice_mcp_headless_answers_over_stdio(tmp_path: Path) -> None:
    """The real command: no window, protocol on stdout, clean exit at end of input."""
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2] / "src")
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "tests", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ]
    done = subprocess.run(
        [sys.executable, "-m", "atboffice", "--mcp", "--headless", str(tmp_path / "none.docx")],
        input="".join(json.dumps(m) + "\n" for m in messages),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    answers = [json.loads(line) for line in done.stdout.splitlines()]
    assert answers[0]["id"] == 1
    assert answers[0]["result"]["serverInfo"]["name"] == "atboffice"
    assert "none.docx" in done.stderr


def test_without_a_client_the_command_ends_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A windowed Windows program that was double-clicked has no standard streams."""
    from atboffice.mcp import cli

    monkeypatch.setattr(sys, "stdin", None)
    assert cli.run_mcp_cli(["--headless"]) == 2


def test_the_mac_app_store_sandbox_gains_no_network_server() -> None:
    """MCP is off in that build instead of asking for more rights."""
    import plistlib

    path = Path(__file__).resolve().parents[2] / "scripts" / "build" / "entitlements_mas.plist"
    assert "com.apple.security.network.server" not in plistlib.loads(path.read_bytes())
