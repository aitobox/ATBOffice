# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #1070: the status bar field, the MCP Console, and Options in step with both."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from atboffice.control.session import get_session_manager, reset_session_manager
from atboffice.core.i18n import SUPPORTED_LOCALES
from atboffice.core.settings import DEFAULT_SETTINGS, get_app_settings
from atboffice.mcp import client_config, telemetry
from atboffice.mcp import server as server_module
from atboffice.mcp.self_test import SelfTestResult
from atboffice.mcp.server import LocalMcpServer, _recorder
from atboffice.mcp.telemetry import McpCallRecord
from atboffice.mcp.tools import ToolSurface
from atboffice.ui.components import mcp_controller as controller_module
from atboffice.ui.components.mcp_controller import mcp_controller
from atboffice.ui.components.mcp_status_widget import McpStatusWidget
from atboffice.ui.dialogs.mcp_console_dialog import McpConsoleDialog


class _Server(LocalMcpServer):
    """The in-app server without the network: it runs when told to, or fails as told."""

    problem = ""

    def start(self) -> Any:
        if self.problem:
            self.report_problem(self.problem)
        else:
            self._last_error = ""
            self._bound_port, self._token = self.port, "the-token"
            self._thread = threading.main_thread()
            self._notify()
        return self.status()

    def stop(self) -> None:
        self._forget_run()
        self._last_error = ""
        self._notify()

    def _publish(self) -> None:
        """Nothing to discover."""


@pytest.fixture(autouse=True)
def server(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[_Server]:
    """A quiet server, an empty history and default choices for each test."""
    monkeypatch.setenv(telemetry.LOG_FILE_ENV, str(tmp_path / "history.jsonl"))
    telemetry.reset_call_history()
    reset_session_manager()
    fake = _Server()
    monkeypatch.setattr(server_module, "_local_server", fake)
    monkeypatch.setattr(server_module, "mcp_available", lambda: True)
    # Starting runs in the background in the product; here it is done when asked.
    monkeypatch.setattr(
        "atboffice.mcp.lifecycle.start_in_background",
        lambda port, *, restrict: (
            server_module.get_local_server(port=port),
            fake.set_restrict_to_open_documents(restrict),
            fake.start(),
        ),
    )
    yield fake
    if controller_module._controller is not None:
        controller_module._controller.close()
        controller_module._controller = None
    dialog, McpConsoleDialog._instance = McpConsoleDialog._instance, None
    if dialog is not None:
        dialog.close()
        dialog.deleteLater()
    settings = get_app_settings()
    for key in ("enable_local_server", "port", "restrict_to_open_documents"):
        settings.set_value(f"mcp/{key}", DEFAULT_SETTINGS[f"mcp/{key}"])
    telemetry.reset_call_history()
    reset_session_manager()


@pytest.fixture
def console(qtbot: Any) -> McpConsoleDialog:
    dialog = McpConsoleDialog.show_console()
    qtbot.addWidget(dialog)
    return dialog


def _record(number: int = 0, **changes: Any) -> McpCallRecord:
    record = McpCallRecord(
        call_id=f"call-{number}",
        timestamp=f"2026-12-26T00:00:{number:02}.000+00:00",
        pid=1,
        transport="http",
        tool_name="execute_command",
        command_name="quire.insert.text",
        document_name="report.docx",
        status="ok",
        duration_ms=12.0,
    )
    return replace(record, **changes)


# -- the status bar field ----------------------------------------------------------------


def test_the_field_goes_through_every_state(qtbot: Any, server: _Server) -> None:
    field = McpStatusWidget()
    qtbot.addWidget(field)
    assert (field.state, field.text()) == ("stopped", "MCP 未启动")

    server.start()
    assert (field.state, field.text()) == ("idle", "MCP: 7345")
    assert "http://127.0.0.1:7345/mcp" in field.toolTip()
    key = server.agent_connected("session-1")
    assert (field.state, field.text()) == ("connected", "AI 助手已连接")

    history = telemetry.get_call_history()
    seen: list[tuple[str, str]] = []

    def run() -> dict[str, Any]:
        seen.append((field.state, field.text()))
        return {"ok": True}

    history.call("execute_command", {"name": "quire.insert.text"}, run)
    assert seen == [("busy", "quire.insert.text")]
    assert field.state == "done"
    field._result_timer.timeout.emit()
    assert field.state == "connected"

    history.call("undo", {}, lambda: {"ok": False, "error": {"code": "x", "message": "why"}})
    assert field.state == "call_failed"
    assert "why" in field.toolTip()
    field._result_timer.timeout.emit()
    server.agent_disconnected(key)
    assert field.state == "idle"

    server.stop()
    server.problem = "Address already in use"
    mcp_controller().start()
    assert field.state == "failed"
    assert "Address already in use" in field.toolTip()


def test_a_result_is_shown_for_three_seconds(qtbot: Any) -> None:
    field = McpStatusWidget()
    qtbot.addWidget(field)
    assert field._result_timer.interval() == 3000
    telemetry.get_call_history().call("list_sessions", {}, lambda: {"ok": True})
    assert field._result_timer.isActive()


def test_the_field_is_as_wide_whatever_it_says(qtbot: Any, server: _Server) -> None:
    """Nothing next to it may move while an agent works."""
    field = McpStatusWidget()
    qtbot.addWidget(field)
    width = field.sizeHint().width()
    server.start()
    assert field.sizeHint().width() == width
    long_name = {"name": "ledger.protect.edit_ranges.list"}
    telemetry.get_call_history().call("execute_command", long_name, lambda: {"ok": True})
    assert field.sizeHint().width() == width
    assert long_name["name"] in field.toolTip()


def test_reports_from_other_threads_arrive_on_the_gui_thread(qtbot: Any, server: _Server) -> None:
    field = McpStatusWidget()
    qtbot.addWidget(field)
    worker = threading.Thread(target=server.start)
    worker.start()
    worker.join()
    assert field.state == "stopped"  # Queued, not called from the other thread.
    qtbot.waitUntil(lambda: field.state == "idle")


def _windows() -> dict[str, Any]:
    from atboffice.ui.shell.lectern_window import LecternWindow
    from atboffice.ui.shell.ledger_window import LedgerWindow
    from atboffice.ui.shell.quire_window import QuireWindow
    from atboffice.ui.shell.start_center import StartCenterWindow

    return {
        "start_center": StartCenterWindow,
        "quire": QuireWindow,
        "ledger": LedgerWindow,
        "lectern": LecternWindow,
    }


@pytest.mark.parametrize("kind", ["start_center", "quire", "ledger", "lectern"])
def test_every_window_shows_the_field_from_the_start(qtbot: Any, kind: str) -> None:
    window = _windows()[kind]()
    qtbot.addWidget(window)
    window.resize(1360, 760)
    window.show()
    field = window.statusBar().findChild(McpStatusWidget, "agentIndicator")
    assert field is not None
    qtbot.waitUntil(lambda: field.isVisible() and not field.lamp_only)
    action = window.menu_bar.action_registry.get_action("tools_mcp_console")
    assert action.isEnabled() and action.isVisible()
    action.trigger()
    assert McpConsoleDialog._instance is not None and McpConsoleDialog._instance.isVisible()


@pytest.mark.parametrize("kind", ["quire", "ledger", "lectern"])
def test_the_field_stands_left_of_the_permanent_fields(qtbot: Any, kind: str) -> None:
    window = _windows()[kind]()
    qtbot.addWidget(window)
    window.resize(1360, 760)
    window.show()
    bar = window.statusBar()
    field = bar.findChild(McpStatusWidget)
    qtbot.waitUntil(field.isVisible)
    QApplication.processEvents()
    assert field.geometry().right() < bar.view_group.geometry().left()
    assert bar.zoom_control.geometry().right() >= bar.width() - 12


def test_the_field_never_takes_room_from_the_others(qtbot: Any) -> None:
    """Text, then the lamp alone, then nothing, as the bar gets narrower."""
    from atboffice.ui.components.office_status_bar import OfficeStatusBar

    holder = QWidget()  # A bar of its own would refuse to get narrower than its fields.
    qtbot.addWidget(holder)
    bar = OfficeStatusBar(holder)
    first = bar.add_field("page", "Page 1", min_width=200)
    bar.add_zoom_control()
    others = bar.sizeHint().width()
    field = McpStatusWidget(bar)
    bar.add_leading_permanent(field)
    field.fit_into(bar)
    holder.show()
    seen = []
    for spare in (400, 40, 0, 40, 400):
        bar.resize(others + spare, 26)
        QApplication.processEvents()
        assert first.width() >= 200
        assert bar.zoom_control.width() >= bar.zoom_control.sizeHint().width()
        shown = "lamp" if field.lamp_only else "text"
        seen.append(shown if field.isVisible() else "nothing")
    assert seen == ["text", "lamp", "nothing", "lamp", "text"]


def test_a_click_opens_the_console(qtbot: Any) -> None:
    field = McpStatusWidget()
    qtbot.addWidget(field)
    qtbot.mouseClick(field, Qt.MouseButton.LeftButton)
    dialog = McpConsoleDialog._instance
    assert dialog is not None and dialog.isVisible()


def test_the_quick_menu_offers_what_applies(qtbot: Any, server: _Server) -> None:
    field = McpStatusWidget()
    qtbot.addWidget(field)

    def items() -> dict[str, Any]:
        menu = field.build_menu()
        field._menu = menu
        return {action.text(): action for action in menu.actions() if action.text()}

    actions = items()
    assert actions["复制连接信息"].isEnabled() is False
    actions["启动 MCP 服务器"].trigger()
    assert server.running
    actions = items()
    actions["复制连接信息"].trigger()
    assert "Bearer the-token" in QApplication.clipboard().text()
    actions["仅限当前打开的文档"].trigger()
    assert server.restrict_to_open_documents is True
    actions["停止 MCP 服务器"].trigger()
    assert not server.running


# -- the console ----------------------------------------------------------------------------


def test_there_is_one_modeless_console(qtbot: Any, console: McpConsoleDialog) -> None:
    assert McpConsoleDialog.show_console() is console
    assert console.isModal() is False
    # It must not keep the application running once every window is closed.
    assert console.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose) is False
    console.close()
    assert McpConsoleDialog.show_console() is console


def test_the_console_starts_and_stops_the_server(
    console: McpConsoleDialog, server: _Server
) -> None:
    assert console.spin_port.isEnabled()
    console.spin_port.setValue(7400)
    console.btn_server.click()
    assert server.running and server.port == 7400
    assert "127.0.0.1:7400" in console.lbl_state.text()
    assert console.spin_port.isEnabled() is False
    assert get_app_settings().get_value("mcp/port") == 7400
    # Running it now is not a wish to have it every time.
    assert console.chk_auto_start.isChecked() is False
    console.btn_server.click()
    assert not server.running
    assert console.spin_port.isEnabled()


def test_a_port_in_use_is_explained(console: McpConsoleDialog, server: _Server) -> None:
    server.problem = "Address already in use"
    console.btn_server.click()
    assert "Address already in use" in console.lbl_notice.text()
    assert console.lbl_notice.isVisible()
    assert console.btn_server.isEnabled()
    server.problem = ""
    console.btn_server.click()
    assert not console.lbl_notice.isVisible()


def test_the_mac_app_store_build_says_why_everything_is_off(
    qtbot: Any, monkeypatch: pytest.MonkeyPatch, server: _Server
) -> None:
    from atboffice.ui.dialogs.options_dialog import OptionsDialog

    monkeypatch.setattr("atboffice.core.distribution.is_mas_build", lambda: True)
    console = McpConsoleDialog.show_console()
    qtbot.addWidget(console)
    controls = (console.btn_server, console.spin_port, console.chk_auto_start, console.chk_restrict)
    assert not any(control.isEnabled() for control in controls)
    assert "Mac App Store" in console.lbl_notice.text()
    assert console.tab_clients.btn_test.isEnabled() is False
    mcp_controller().start()
    assert not server.running

    field = McpStatusWidget()
    qtbot.addWidget(field)
    assert field.state == "unsupported"
    options = OptionsDialog()
    qtbot.addWidget(options)
    assert options.chk_mcp_server.isEnabled() is False
    assert "Mac App Store" in options.lbl_mcp_status.text()


def test_options_and_the_console_show_the_same_choices(
    qtbot: Any, console: McpConsoleDialog, server: _Server
) -> None:
    from atboffice.ui.dialogs.options_dialog import OptionsDialog

    console.chk_restrict.setChecked(True)
    console.chk_auto_start.setChecked(True)
    options = OptionsDialog()
    qtbot.addWidget(options)
    assert options.chk_mcp_restrict.isChecked() and options.chk_mcp_server.isChecked()

    options.chk_mcp_restrict.setChecked(False)
    options.spin_mcp_port.setValue(7401)
    options.save_to_settings()
    assert server.running and server.port == 7401
    assert server.restrict_to_open_documents is False
    assert console.chk_restrict.isChecked() is False
    assert console.spin_port.value() == 7401
    assert "127.0.0.1:7401" in console.lbl_state.text()

    options.chk_mcp_server.setChecked(False)
    options.save_to_settings()
    assert not server.running
    assert console.chk_auto_start.isChecked() is False


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_the_options_controls_are_not_squeezed(qtbot: Any, locale: str) -> None:
    from atboffice.core.i18n import get_i18n_manager
    from atboffice.ui.dialogs.options_dialog import OptionsDialog

    get_i18n_manager().set_locale(locale)
    options = OptionsDialog()
    qtbot.addWidget(options)
    options.tab_widget.setCurrentWidget(options.tab_agent)
    options.show()
    QApplication.processEvents()
    for control in (
        options.chk_mcp_server,
        options.spin_mcp_port,
        options.btn_mcp_copy,
        options.btn_mcp_console,
        options.chk_mcp_restrict,
    ):
        needed, given = control.minimumSizeHint(), control.size()
        assert given.height() >= needed.height(), control.text()
        assert given.width() >= needed.width(), control.text()


def test_options_opens_the_console_out_of_the_way_of_its_own_dialog(qtbot: Any) -> None:
    from atboffice.ui.dialogs.options_dialog import OptionsDialog

    options = OptionsDialog()
    qtbot.addWidget(options)
    options.show()
    options.btn_mcp_console.click()
    assert not options.isVisible()
    assert McpConsoleDialog._instance is not None and McpConsoleDialog._instance.isVisible()


# -- the log -----------------------------------------------------------------------------------


def test_a_call_appears_and_is_updated_in_place(console: McpConsoleDialog) -> None:
    log = console.tab_log
    history = telemetry.get_call_history()
    rows: list[str] = []

    def run() -> dict[str, Any]:
        rows.append(log.table.item(0, 3).text())
        return {"ok": True}

    history.call("open_document", {"path": "/x/a.docx", "password": "hunter2"}, run)
    assert rows == ["进行中"]
    assert log.table.rowCount() == 1
    assert log.table.item(0, 3).text() == "成功"
    log.table.selectRow(0)
    assert "hunter2" not in log.txt_detail.toPlainText()
    assert '"password": "***"' in log.txt_detail.toPlainText()
    log.btn_copy.click()
    assert json.loads(QApplication.clipboard().text())["tool_name"] == "open_document"


def test_filters_combine_and_apply_to_new_calls(console: McpConsoleDialog) -> None:
    log = console.tab_log
    log.add_record(_record(1))
    log.add_record(_record(2, status="error", transport="stdio-bridge", error_message="boom"))
    log.add_record(_record(3, document_name="budget.xlsx"))
    assert log.table.rowCount() == 3
    assert log.table.item(0, 2).text() == "budget.xlsx"  # The newest comes first.

    log.txt_keyword.setText("REPORT quire")
    assert [r.call_id for r in log.shown()] == ["call-1", "call-2"]
    log.combo_status.setCurrentIndex(log.combo_status.findData("error"))
    assert [r.call_id for r in log.shown()] == ["call-2"]
    log.add_record(_record(4))
    assert log.table.rowCount() == 1
    log.combo_transport.setCurrentIndex(log.combo_transport.findData("http"))
    assert log.table.rowCount() == 0
    assert log.btn_export.isEnabled() is False


def test_the_history_on_disk_is_merged_in(console: McpConsoleDialog) -> None:
    log = console.tab_log
    disk = telemetry.HistoryLog()
    for number in (1, 2):
        disk.append(_record(number, transport="headless-stdio"))
    log.add_record(_record(2))
    log.btn_history.click()
    assert [r.call_id for r in log.shown()] == ["call-1", "call-2"]
    log.btn_clear.click()
    assert log.table.rowCount() == 0
    log.btn_history.click()
    assert log.table.rowCount() == 2


@pytest.mark.parametrize("name", ["out.jsonl", "out.txt"])
def test_what_is_shown_can_be_exported(
    console: McpConsoleDialog, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    log = console.tab_log
    log.add_record(_record(1))
    log.add_record(_record(2, status="error", error_message="line\nbreak"))
    log.combo_status.setCurrentIndex(log.combo_status.findData("error"))
    target = tmp_path / name
    monkeypatch.setattr(
        "atboffice.ui.dialogs.mcp_console_log.QFileDialog.getSaveFileName",
        lambda *args, **kwargs: (str(target), ""),
    )
    log.btn_export.click()
    lines = target.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    if name.endswith("jsonl"):
        assert json.loads(lines[0])["call_id"] == "call-2"
    else:
        assert "quire.insert.text" in lines[0] and "line break" in lines[0]


def test_only_the_latest_agent_step_can_be_undone_from_the_log(
    qtbot: Any, console: McpConsoleDialog
) -> None:
    from atboffice.modules.writer.io.adapters import document_plain_text
    from atboffice.ui.shell.quire_window import QuireWindow

    window = QuireWindow()
    qtbot.addWidget(window)
    session = window.ensure_session()
    surface = ToolSurface()
    record = _recorder(surface)

    def insert(text: str) -> None:
        arguments = {
            "session_id": session.session_id,
            "name": "quire.insert.text",
            "params": {"text": text},
        }
        record("execute_command", arguments, lambda: surface.execute_command(**arguments))

    insert("one ")
    insert("two ")
    log = console.tab_log
    log.table.selectRow(1)
    assert log.btn_undo.isEnabled() is False, "an earlier step would take later ones with it"
    log.table.selectRow(0)
    assert log.btn_undo.isEnabled() is True
    log.btn_undo.click()
    assert document_plain_text(session.document).strip() == "one"
    assert log.btn_undo.isEnabled() is False
    window.set_modified(False)


# -- client setup --------------------------------------------------------------------------------


def _config(console: McpConsoleDialog, client: str) -> str:
    combo = console.tab_clients.combo_client
    combo.setCurrentIndex(combo.findData(client))
    return console.tab_clients.txt_config.toPlainText()


@pytest.mark.parametrize("client", ["claude-desktop", "cursor", "antigravity"])
def test_a_client_gets_settings_it_can_paste(console: McpConsoleDialog, client: str) -> None:
    entry = json.loads(_config(console, client))["mcpServers"]["atboffice"]
    assert entry["args"][-1] == "--mcp"
    assert client_config.config_location(client) in console.tab_clients.lbl_location.text()
    console.tab_clients.rb_headless.setChecked(True)
    entry = json.loads(_config(console, client))["mcpServers"]["atboffice"]
    assert entry["args"][-2:] == ["--mcp", "--headless"]
    console.tab_clients.btn_copy.click()
    assert json.loads(QApplication.clipboard().text())["mcpServers"]["atboffice"] == entry


def test_claude_code_gets_a_command_line(console: McpConsoleDialog) -> None:
    text = _config(console, "claude-code")
    assert text.startswith("claude mcp add ")
    assert " atboffice -- " in text and text.endswith("--mcp")


def test_a_direct_connection_needs_the_running_server(
    console: McpConsoleDialog, server: _Server
) -> None:
    assert _config(console, "http") == ""
    assert console.tab_clients.btn_copy.isEnabled() is False
    server.start()
    entry = json.loads(console.tab_clients.txt_config.toPlainText())["mcpServers"]["atboffice"]
    assert entry["url"] == "http://127.0.0.1:7345/mcp"
    assert entry["headers"] == {"Authorization": "Bearer the-token"}


@pytest.mark.parametrize(
    ("platform", "files", "environment", "expected"),
    [
        ("win32", ["ATBOffice.exe"], {}, "ATBOffice.exe"),
        ("darwin", ["ATBOffice.exe"], {}, "ATBOffice.exe"),
        ("linux", ["ATBOffice.exe"], {"APPIMAGE": "/opt/ATBOffice.AppImage"}, "ATBOffice.AppImage"),
    ],
)
def test_a_packaged_application_names_its_own_program(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    platform: str,
    files: list[str],
    environment: dict[str, str],
    expected: str,
) -> None:
    for name in files:
        (tmp_path / name).write_bytes(b"")
    fake_sys = SimpleNamespace(
        platform=platform,
        frozen=True,
        # What Nuitka reports in a standalone build: a program that is not there.
        executable=str(tmp_path / "python"),
        argv=[str(tmp_path / files[0])],
        modules={},
    )
    monkeypatch.setattr(client_config, "sys", fake_sys)
    monkeypatch.delenv("APPIMAGE", raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    command = client_config.launch_command(headless=True)
    assert Path(command.program).name == expected
    assert command.arguments == ("--mcp", "--headless")


def test_an_uninstalled_checkout_tells_python_where_it_is(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.metadata

    def missing(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(client_config.importlib.metadata, "version", missing)
    command = client_config.launch_command()
    assert (Path(command.environment["PYTHONPATH"]) / "atboffice").is_dir()
    assert "-e PYTHONPATH=" in client_config.client_config("claude-code").replace("'", "")


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (SelfTestResult("atboffice", "1", ("a", "b")), "可用工具：2"),
        (SelfTestResult(problem="No such file"), "No such file"),
    ],
)
def test_the_connection_test_reports_its_outcome(
    qtbot: Any,
    console: McpConsoleDialog,
    monkeypatch: pytest.MonkeyPatch,
    result: SelfTestResult,
    expected: str,
) -> None:
    commands: list[list[str]] = []

    def run(command: list[str], environment: Any) -> SelfTestResult:
        commands.append(command)
        assert threading.current_thread() is not threading.main_thread()
        return result

    monkeypatch.setattr("atboffice.ui.dialogs.mcp_console_clients.run_self_test", run)
    tab = console.tab_clients
    tab.btn_test.click()
    assert tab.btn_test.isEnabled() is False
    qtbot.waitUntil(lambda: expected in tab.lbl_result.text())
    assert tab.btn_test.isEnabled() is True
    assert commands[0][-1] == "--mcp"


# -- open sessions -------------------------------------------------------------------------


def test_sessions_are_listed_and_can_be_shown(
    qtbot: Any, console: McpConsoleDialog, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    surface = ToolSurface()
    created = surface.create_document("writer", str(tmp_path / "draft.docx"))
    session = get_session_manager().require(created["session"]["session_id"])
    tab = console.tab_sessions
    console.tabs.setCurrentWidget(tab)
    assert [tab.table.item(0, c).text() for c in (0, 1, 4)] == ["draft.docx", "Quire", "后台"]
    assert tab.btn_open.isEnabled() is False

    tab.table.selectRow(0)
    assert tab.btn_open.text() == "在窗口中打开"
    tab.btn_open.click()
    window = session.window
    assert window is not None
    qtbot.addWidget(window)
    assert tab.selected_id() == session.session_id
    assert tab.btn_open.text() == "转到窗口"
    tab.table.cellDoubleClicked.emit(0, 0)
    assert session.window is window

    window.set_modified(False)
    window.close()
    tab.refresh()
    assert tab.table.rowCount() == 0


def test_the_session_list_rests_while_nobody_looks(console: McpConsoleDialog) -> None:
    tab = console.tab_sessions
    assert tab._timer.isActive() is False
    console.tabs.setCurrentWidget(tab)
    assert tab._timer.isActive() is True
    console.hide()
    assert tab._timer.isActive() is False


# -- language ------------------------------------------------------------------------------


def test_everything_follows_a_language_change(
    qtbot: Any, console: McpConsoleDialog, server: _Server
) -> None:
    from atboffice.core.i18n import get_i18n_manager

    field = McpStatusWidget()
    qtbot.addWidget(field)
    get_i18n_manager().set_locale("en")
    field.retranslate_ui()
    assert console.windowTitle() == "AI Assistant (MCP) Console"
    titles = [console.tabs.tabText(i) for i in range(3)]
    assert titles == ["Communication Log", "Client Setup", "Open Documents"]
    assert console.btn_server.text() == "Start MCP Server"
    assert console.tab_clients.btn_test.text() == "Test Connection"
    assert console.tab_sessions.table.horizontalHeaderItem(0).text() == "Document"
    assert field.text() == "MCP is off"
