# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #684: a person and an agent editing the same open window.

The window and the agent share one DocumentSession, so an agent's edit appears
on screen at once, lands in the window's own undo stack, and the person's Ctrl+Z
reverts it. Nothing here goes near the MCP SDK: the tool surface is the Control
layer plus a window, and that is what a live session is.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from atboffice.control.commands import CommandBus, CommandRegistry
from atboffice.control.session import ORIGIN_AGENT, reset_session_manager
from atboffice.mcp.tools import ERROR_NO_GUI, ToolSurface
from atboffice.mcp.windows import attach_window_to_session, detach_window, gui_is_available


@pytest.fixture(autouse=True)
def _global_sessions() -> Any:
    """show_document goes through the process-wide registry the shell uses."""
    reset_session_manager()
    yield
    reset_session_manager()


@pytest.fixture
def live(registry: CommandRegistry, qtbot: Any, workbook: Path) -> Any:
    """A Ledger window, its session, and a tool surface onto the same registry."""
    from types import SimpleNamespace

    from atboffice.control.session import get_session_manager
    from atboffice.ui.shell.ledger_window import LedgerWindow

    window = LedgerWindow(file_path=None)
    qtbot.addWidget(window)
    assert window.open_file(workbook) is True

    sessions = get_session_manager()
    session = window.ensure_session()
    surface = ToolSurface(CommandBus(registry, sessions), sessions)
    return SimpleNamespace(window=window, session=session, surface=surface, sessions=sessions)


def _cell(window: Any, row: int, column: int) -> Any:
    return window.workbook.sheets[0].get_cell_value(row, column)


# -- an agent editing a window the person has open ------------------------------


def test_an_agent_edit_reaches_the_open_window(live: Any) -> None:
    """execute_command writes into the very model the grid is painting."""
    result = live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 3, "column": 2, "value": "由助手写入"},
    )

    assert result["ok"] is True
    assert _cell(live.window, 3, 2) == "由助手写入"
    assert live.session.has_window is True


def test_the_window_repaints_after_an_agent_edit(live: Any, monkeypatch: Any) -> None:
    """The ChangeEvent is what tells the view to redraw."""
    repaints: list[int] = []
    monkeypatch.setattr(
        type(live.window),
        "refresh_after_external_change",
        lambda self: repaints.append(1),
    )

    live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 1, "column": 1, "value": "x"},
    )

    assert repaints == [1]


def test_the_person_does_not_trigger_the_external_refresh(live: Any, monkeypatch: Any) -> None:
    """A UI command already repaints itself; no second pass."""
    repaints: list[int] = []
    monkeypatch.setattr(
        type(live.window),
        "refresh_after_external_change",
        lambda self: repaints.append(1),
    )

    live.surface.bus.execute(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 1, "column": 1, "value": "x"},
        origin="ui",
    )

    assert repaints == []


def test_ctrl_z_reverts_an_agent_edit(live: Any) -> None:
    """The person's own Undo takes back what the agent did."""
    before = _cell(live.window, 4, 4)
    live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 4, "column": 4, "value": "由助手写入"},
    )
    assert _cell(live.window, 4, 4) == "由助手写入"

    history = live.window.undo_service()
    assert history.origins("undo")[0] == ORIGIN_AGENT

    live.window.undo()

    assert _cell(live.window, 4, 4) == before


def test_an_agent_can_undo_through_the_surface(live: Any) -> None:
    live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 6, "column": 1, "value": "由助手写入"},
    )

    undone = live.surface.undo(live.session.session_id)

    assert undone["ok"] is True
    assert _cell(live.window, 6, 1) in (None, "")


def test_the_history_tool_shows_who_made_each_step(live: Any) -> None:
    live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 2, "column": 2, "value": "a"},
    )
    live.surface.bus.execute(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 2, "column": 3, "value": "b"},
        origin="ui",
    )

    answer = live.surface.history(live.session.session_id)

    assert answer["ok"] is True
    origins = [step["origin"] for step in answer["undo"]]
    assert origins == ["ui", ORIGIN_AGENT]


def test_a_stale_revision_is_refused_with_the_current_one(live: Any) -> None:
    """The agent's view of the document was out of date; it is told so."""
    live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 0, "column": 1, "value": "first"},
    )

    refused = live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 0, "column": 1, "value": "second"},
        expected_revision=0,
    )

    assert refused["ok"] is False
    assert refused["error"]["code"] == "stale_revision"
    assert refused["error"]["current_revision"] == live.session.revision
    assert _cell(live.window, 0, 1) == "first"


def test_a_half_typed_cell_is_flushed_before_an_agent_edit(live: Any) -> None:
    """The person's keystrokes go into the model first, so nothing is lost."""
    flushed: list[str] = []
    live.window.flush_pending_edits = lambda: flushed.append("flushed")  # type: ignore[method-assign]

    live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 7, "column": 1, "value": "x"},
    )

    assert flushed == ["flushed"]


def test_an_agent_edit_from_another_thread_runs_on_the_gui_thread(live: Any, qapp: Any) -> None:
    """Qt models must not be touched off-thread; the bus marshals the call."""
    threads: list[int] = []
    outcome: dict[str, Any] = {}

    original = live.window.workbook.sheets[0].set_cell_value

    def record_and_set(row: int, column: int, value: Any) -> Any:
        threads.append(threading.get_ident())
        return original(row, column, value)

    live.window.workbook.sheets[0].set_cell_value = record_and_set  # type: ignore[method-assign]

    def worker() -> None:
        outcome["result"] = live.surface.execute_command(
            live.session.session_id,
            "ledger.cell.set_value",
            {"row": 8, "column": 1, "value": "off-thread"},
        )

    thread = threading.Thread(target=worker, name="agent")
    thread.start()
    while thread.is_alive():
        qapp.processEvents()
    thread.join(timeout=10)

    assert outcome["result"]["ok"] is True
    assert threads == [threading.get_ident()]
    assert _cell(live.window, 8, 1) == "off-thread"


def test_saving_from_the_agent_marks_the_window_saved(live: Any) -> None:
    live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 9, "column": 1, "value": "saved"},
    )
    assert live.session.dirty is True

    saved = live.surface.save_document(live.session.session_id)

    assert saved["ok"] is True
    assert live.session.dirty is False


def test_a_save_as_from_the_agent_moves_the_window(live: Any, tmp_path: Path) -> None:
    """The window must not keep pointing at the old file after an agent saves elsewhere."""
    target = tmp_path / "elsewhere.xlsx"
    live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 1, "column": 1, "value": "x"},
    )

    saved = live.surface.save_document(live.session.session_id, path=str(target))

    assert saved["ok"] is True
    assert live.window.current_file_path == target.resolve()
    assert live.window.is_modified is False


def test_a_windowed_save_runs_on_the_gui_thread(live: Any, qapp: Any) -> None:
    """Reading a windowed document off-thread is not safe, so the save marshals."""
    threads: list[int] = []
    outcome: dict[str, Any] = {}

    from atboffice.control import runtime as runtime_module

    original_saver = runtime_module.get_loader("spreadsheet").save

    def record_and_save(model: Any, target: Any, source: Any) -> Any:
        threads.append(threading.get_ident())
        return original_saver(model, target, source)

    monkey = runtime_module.DocumentLoader(
        kind="spreadsheet",
        extensions=runtime_module.get_loader("spreadsheet").extensions,
        load=runtime_module.get_loader("spreadsheet").load,
        save=record_and_save,
    )
    runtime_module.register_loader(monkey)

    def worker() -> None:
        outcome["result"] = live.surface.save_document(live.session.session_id)

    thread = threading.Thread(target=worker, name="agent-save")
    thread.start()
    while thread.is_alive():
        qapp.processEvents()
    thread.join(timeout=30)

    try:
        assert outcome["result"]["ok"] is True
        assert threads, "the writer never ran"
        assert set(threads) == {threading.get_ident()}
    finally:
        runtime_module.reset_loaders()


def test_closing_a_document_with_a_window_is_refused(live: Any) -> None:
    """An agent must not close a window out from under the person."""
    refused = live.surface.close_document(live.session.session_id, discard=True)

    assert refused["ok"] is False
    assert live.sessions.get(live.session.session_id) is live.session


# -- show_document --------------------------------------------------------------


def test_show_document_attaches_a_window_to_a_headless_session(
    qtbot: Any, registry: CommandRegistry, workbook: Path, on_screen: None
) -> None:
    """An agent opens a file with no window, then asks for one."""
    from atboffice.control.session import get_session_manager

    sessions = get_session_manager()
    surface = ToolSurface(CommandBus(registry, sessions), sessions)
    opened = surface.open_document(str(workbook))
    session_id = opened["session"]["session_id"]
    surface.execute_command(
        session_id, "ledger.cell.set_value", {"row": 2, "column": 2, "value": "headless"}
    )

    shown = surface.show_document(session_id)

    assert shown["ok"] is True
    session = sessions.require(session_id)
    window = session.window
    assert window is not None
    qtbot.addWidget(window)
    try:
        assert window.workbook is session.model
        assert window.workbook.sheets[0].get_cell_value(2, 2) == "headless"
        assert shown["session"]["has_window"] is True
    finally:
        window.set_modified(False)
        window.close()


def test_show_document_is_idempotent(live: Any) -> None:
    """A window that is already showing the session is left alone."""
    shown = live.surface.show_document(live.session.session_id)

    assert shown["ok"] is True
    assert live.session.window is live.window


def test_only_windows_py_reaches_the_shell(qapp: Any) -> None:
    """The MCP package stays GUI-free apart from the one window-attach module."""
    from tests.architecture.layer_rules import LayerRule, check_rule

    rule = LayerRule(
        layer="MCP",
        package="atboffice.mcp",
        forbidden=("PySide6.QtWidgets", "atboffice.ui"),
        exempt_modules=("atboffice.mcp.windows",),
    )
    assert check_rule(rule) == []


def test_gui_is_available_in_a_widget_process(qapp: Any, on_screen: None) -> None:
    assert gui_is_available() is True


def test_an_offscreen_process_has_no_gui(qapp: Any) -> None:
    """Nobody would see a window there, so show_document must say so."""
    assert gui_is_available() is False


def test_attaching_without_a_widget_application_is_refused(monkeypatch: Any) -> None:
    """A headless server says so instead of crashing inside Qt."""
    from atboffice.control.session import get_session_manager
    from atboffice.mcp import windows as windows_module

    monkeypatch.setattr(windows_module, "gui_is_available", lambda: False)
    session = get_session_manager().create(kind="spreadsheet", model=object())

    with pytest.raises(RuntimeError, match="running headless"):
        attach_window_to_session(session)


def test_show_document_reports_no_gui_instead_of_raising(
    registry: CommandRegistry, monkeypatch: Any
) -> None:
    from atboffice.control.session import get_session_manager
    from atboffice.mcp import windows as windows_module

    monkeypatch.setattr(windows_module, "gui_is_available", lambda: False)
    sessions = get_session_manager()
    session = sessions.create(kind="spreadsheet", model=object())
    surface = ToolSurface(CommandBus(registry, sessions), sessions)

    answer = surface.show_document(session.session_id)

    assert answer["ok"] is False
    assert answer["error"]["code"] == ERROR_NO_GUI


def test_detaching_leaves_the_session_open(live: Any) -> None:
    """Closing the window must not close the agent's document."""
    detach_window(live.session, live.window)

    assert live.session.has_window is False
    assert live.session.closed is False
    assert live.sessions.get(live.session.session_id) is live.session


# -- the status bar indicator ----------------------------------------------------


def test_the_status_bar_says_when_an_agent_is_connected(live: Any) -> None:
    """A quiet marker, shown only while an agent is actually connected."""
    from atboffice.mcp.server import get_local_server

    label = live.window._agent_indicator
    assert label is not None
    assert label.isVisible() is False

    server = get_local_server()
    try:
        server.agent_connected()
        assert label.text() != ""
    finally:
        server.agent_disconnected()


def test_a_status_change_from_the_server_thread_reaches_the_window(live: Any, qapp: Any) -> None:
    """The server runs in its own thread; the status bar may only be touched on the GUI one."""
    from atboffice.mcp.server import get_local_server

    label = live.window._agent_indicator
    assert label is not None
    server = get_local_server()

    def connect_from_another_thread() -> None:
        server.agent_connected()

    worker = threading.Thread(target=connect_from_another_thread, name="mcp-server")
    worker.start()
    worker.join(timeout=10)
    # Nothing has reached the label yet: the signal is queued, not called.
    for _ in range(20):
        qapp.processEvents()
        if label.text():
            break

    try:
        assert label.text() != ""
    finally:
        server.agent_disconnected()
        qapp.processEvents()


def test_the_status_bar_says_when_an_agent_is_editing(live: Any) -> None:
    """An agent's edit is announced, not silent."""
    label = live.window._agent_indicator
    assert label is not None

    live.surface.execute_command(
        live.session.session_id,
        "ledger.cell.set_value",
        {"row": 1, "column": 2, "value": "x"},
    )

    assert label.text() != ""
