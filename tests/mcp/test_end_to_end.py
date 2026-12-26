# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #1071: whole conversations, from the client's process to the page on screen.

The agent is a real ``python -m atboffice --mcp`` process. For live editing it
reaches the in-app server of this process, whose windows are real, through the
bridge; headlessly it works on its own.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtGui import QImage

from atboffice.control.session import get_session_manager, reset_session_manager
from atboffice.core.window_manager import WindowManager
from atboffice.mcp import discovery, telemetry
from atboffice.mcp.server import LocalMcpServer, mcp_available
from tests.mcp.conftest import McpProcess

pytestmark = pytest.mark.skipif(
    not mcp_available(), reason="the optional 'mcp' dependency is not installed"
)

RED = "FF0000"


@pytest.fixture
def desktop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, off_thread: Any, qtbot: Any
) -> Iterator[SimpleNamespace]:
    """A running application: its in-app server, and an agent connected through the bridge."""
    monkeypatch.setenv(discovery.RUNTIME_FILE_ENV, str(tmp_path / "state" / "runtime.json"))
    monkeypatch.setenv(telemetry.LOG_FILE_ENV, str(tmp_path / "state" / "history.jsonl"))
    telemetry.reset_call_history()
    reset_session_manager()
    windows: list[Any] = []

    def show(window: Any) -> Any:
        windows.append(window)
        qtbot.addWidget(window)
        window.resize(1100, 800)
        window.show()
        return window

    server = LocalMcpServer(port=0)
    assert server.start().running is True
    agent = McpProcess()
    off_thread(agent.hello)
    yield SimpleNamespace(server=server, agent=agent, show=show, ask=off_thread)
    off_thread(agent.close)
    server.stop()
    for window in windows:
        window.set_modified(False)
        window.close()
    telemetry.reset_call_history()
    reset_session_manager()


def _picture(widget: Any, qapp: Any) -> QImage:
    """What a widget shows once pending repaints are done."""
    qapp.processEvents()
    image: QImage = widget.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    return image


def _red_pixels(image: QImage) -> int:
    count = 0
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            count += color.red() > 200 and color.green() < 90 and color.blue() < 90
    return count


# -- Quire ------------------------------------------------------------------------------


def test_an_agent_co_edits_a_document_in_quire(desktop: Any, qapp: Any, tmp_path: Path) -> None:
    """Read, colour the third paragraph, add a table; the person undoes it with Ctrl+Z."""
    from atboffice.modules.writer.io.adapters import document_plain_text
    from atboffice.modules.writer.models.document import Table

    source = tmp_path / "report.txt"
    source.write_text("Title\nFirst part\nThird paragraph\nThe end\n", encoding="utf-8")
    window = desktop.show(WindowManager.get_instance().open_quire(str(source)))
    canvas = window.writer_view.canvas_view
    viewport = canvas.viewport()
    before_text, before_picture = document_plain_text(canvas.doc), _picture(viewport, qapp)
    assert _red_pixels(before_picture) == 0
    agent = desktop.agent

    def edit() -> dict[str, Any]:
        opened = agent.tool("open_document", path=str(source))
        assert opened["session"]["has_window"] is True, "a second copy was opened"
        session_id = opened["session"]["session_id"]
        read = agent.command(session_id, "quire.read.text")
        third = read["paragraphs"][2]
        assert third["text"] == "Third paragraph"
        whole = {"start": [2, 0], "end": [2, len(third["text"])]}
        agent.command(session_id, "quire.format.run", range=whole, color=RED)
        end = [3, len("The end")]
        agent.command(
            session_id, "quire.table.insert", rows=2, cols=2, range={"start": end, "end": end}
        )
        agent.command(
            session_id, "quire.table.set_cells", table=0, values=[["Part", "Sum"], ["A", "42"]]
        )
        return dict(agent.tool("history", session_id=session_id))

    history = desktop.ask(edit)
    assert [step["origin"] for step in history["undo"]] == ["agent"] * 3
    run = canvas.doc.main.paras[2].runs[0]
    assert run.r_pr.color == RED
    tables = [block for block in canvas.doc.main.blocks if isinstance(block, Table)]
    assert len(tables) == 1
    assert "Part\tSum\nA\t42" in document_plain_text(canvas.doc)
    after = _picture(viewport, qapp)
    assert _red_pixels(after) > 20, "the page was not repainted"
    assert window.is_modified is True

    for _ in range(3):
        window.undo()
    assert document_plain_text(canvas.doc) == before_text
    assert canvas.doc.main.paras[2].runs[0].r_pr.color != RED
    assert _red_pixels(_picture(viewport, qapp)) == 0
    assert window.undo_service().can_undo() is False


# -- Lectern ------------------------------------------------------------------------------


def test_an_agent_co_edits_a_deck_in_lectern(desktop: Any, qapp: Any) -> None:
    """Change a title, add a shape and a table; one Ctrl+Z for each."""
    window = desktop.show(WindowManager.get_instance().open_lectern())
    canvas = window.presentation_view.workspace.canvas_view
    slide = window.presentation.slides[0]
    count, title = len(slide.shapes), slide.shapes[0].id
    before = _picture(canvas, qapp)
    agent = desktop.agent

    def session_id() -> str:
        return str(agent.tool("list_sessions")["sessions"][0]["session_id"])

    sid = desktop.ask(session_id)
    desktop.ask(
        lambda: agent.command(sid, "lectern.text.set", slide=0, shape_id=title, text="Agenda")
    )
    titled = _picture(canvas, qapp)
    assert titled != before, "the slide was not redrawn"
    desktop.ask(
        lambda: agent.command(
            sid,
            "lectern.shape.insert",
            slide=0,
            geom="rect",
            x=100,
            y=100,
            w=200,
            h=80,
            fill={"color": f"#{RED}"},
        )
    )
    with_shape = _picture(canvas, qapp)
    assert _red_pixels(with_shape) > _red_pixels(titled)
    desktop.ask(
        lambda: agent.command(
            sid, "lectern.table.insert", slide=0, rows=2, cols=2, data=[["a", "b"], ["c", "d"]]
        )
    )
    assert len(window.presentation.slides[0].shapes) == count + 2

    window.undo()
    assert len(window.presentation.slides[0].shapes) == count + 1
    window.undo()
    assert len(window.presentation.slides[0].shapes) == count
    assert _red_pixels(_picture(canvas, qapp)) == _red_pixels(titled)
    window.undo()
    history = desktop.ask(lambda: agent.tool("history", session_id=sid))
    assert history["undo"] == []
    assert [step["origin"] for step in history["redo"]] == ["agent"] * 3


# -- Ledger ----------------------------------------------------------------------------------


def test_an_agent_edits_exports_and_describes_a_workbook_in_ledger(
    desktop: Any, workbook: Path, tmp_path: Path
) -> None:
    window = desktop.show(WindowManager.get_instance().open_ledger(str(workbook)))
    sheet = window.workbook.sheets[0]
    agent = desktop.agent

    def work() -> dict[str, Any]:
        sid = agent.tool("list_sessions")["sessions"][0]["session_id"]
        agent.command(sid, "ledger.cell.set_values", range="A2:B2", values=[["total", 42]])
        overview = agent.tool("read_document_overview", session_id=sid)["overview"]
        for name in ("book.pdf", "book.csv"):
            done = agent.tool("export_document", session_id=sid, target_path=str(tmp_path / name))
            assert done["ok"] is True, done
            # The window still shows the workbook, not the exported copy.
            assert done["session"]["path"] == str(workbook)
        return dict(overview)

    overview = desktop.ask(work)
    assert overview["sheets"][0]["used_range"] == "A1:B2"
    assert overview["active_sheet"] == "Sheet1"
    assert (tmp_path / "book.pdf").read_bytes().startswith(b"%PDF")
    assert "total,42" in (tmp_path / "book.csv").read_text(encoding="utf-8-sig")
    assert window.current_file_path == workbook.resolve()

    assert sheet.get_cell_value(1, 1) == 42
    window.undo()
    assert sheet.get_cell_value(1, 1) in (None, "")
    assert sheet.get_cell_value(0, 0) == "hello"


# -- the bridge ---------------------------------------------------------------------------------


def test_calls_through_the_bridge_are_recorded_as_such(desktop: Any, workbook: Path) -> None:
    desktop.show(WindowManager.get_instance().open_ledger(str(workbook)))
    status = desktop.ask(lambda: desktop.agent.tool("get_runtime_status"))
    assert (status["mode"], status["window_count"]) == ("live_gui", 1)
    assert desktop.server.token not in str(status)
    # The agent is seen between its calls, not only during them, and as one agent.
    assert desktop.server.status().agents_connected == 1

    record = telemetry.get_call_history().records[-1]
    assert (record.tool_name, record.transport) == ("get_runtime_status", "stdio-bridge")
    assert telemetry.HistoryLog().read()[-1].transport == "stdio-bridge"


def test_an_agent_is_told_when_the_application_stops_listening(
    desktop: Any, workbook: Path
) -> None:
    """Every time, and without starting to edit the file behind the person's back."""
    window = desktop.show(WindowManager.get_instance().open_ledger(str(workbook)))
    agent = desktop.agent
    sid = desktop.ask(lambda: agent.tool("list_sessions")["sessions"][0]["session_id"])
    desktop.server.stop()
    content = workbook.read_bytes()

    arguments = {
        "session_id": sid,
        "name": "ledger.cell.set_values",
        "params": {"range": "A1", "values": [["lost"]]},
    }
    for _ in range(2):
        answer = desktop.ask(
            lambda: agent.ask("tools/call", name="execute_command", arguments=arguments)
        )
        assert "reconnect" in answer["error"]["message"]
        assert "--headless" in answer["error"]["message"]
    assert window.workbook.sheets[0].get_cell_value(0, 0) == "hello"
    assert workbook.read_bytes() == content


# -- headless --------------------------------------------------------------------------------------


def test_a_headless_agent_writes_a_document_from_nothing(mcp_process: Any, tmp_path: Path) -> None:
    """Create, edit, export and save, in a process that never shows anything."""
    from atboffice.modules.writer.io.adapters import document_plain_text, read_document

    agent = mcp_process("--headless")
    target, pdf = tmp_path / "letter.docx", tmp_path / "letter.pdf"
    created = agent.tool("create_document", kind="writer", path=str(target))
    sid = created["session"]["session_id"]
    agent.command(sid, "quire.insert.text", text="Dear reader\nGoodbye")
    assert agent.tool("show_document", session_id=sid)["error"]["code"] == "no_gui"
    assert agent.tool("export_document", session_id=sid, target_path=str(pdf))["ok"] is True
    assert agent.tool("save_document", session_id=sid)["ok"] is True
    status = agent.tool("get_runtime_status")
    assert (status["mode"], status["window_count"]) == ("headless", 0)
    assert agent.tool("close_document", session_id=sid)["ok"] is True

    assert pdf.read_bytes().startswith(b"%PDF")
    text = document_plain_text(read_document(target).model)
    assert text.splitlines()[:2] == ["Dear reader", "Goodbye"]
    # Nothing of it happened in this process.
    assert all(session.path != target for session in get_session_manager().sessions)
