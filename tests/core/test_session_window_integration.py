# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issues #678, #681, #684: an editor window and its DocumentSession are one document.

The window keeps owning its view and its undo history; the session is how the
Control layer and an agent reach the same document, so there is never a second
model behind the same file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.control.session import SessionManager, reset_session_manager
from atboffice.core.window_manager import WindowManager


@pytest.fixture(autouse=True)
def _fresh_sessions() -> Any:
    """Each test starts with an empty session registry."""
    reset_session_manager()
    yield
    reset_session_manager()


@pytest.fixture
def ledger(qtbot: Any) -> Any:
    from atboffice.ui.shell.ledger_window import LedgerWindow

    win = LedgerWindow(file_path=None)
    qtbot.addWidget(win)
    return win


def _workbook(tmp_path: Path, name: str = "book.xlsx") -> Path:
    from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

    target = tmp_path / name
    workbook = WorkbookModel()
    workbook.sheets[0].set_cell_value(0, 0, "A1")
    write_xlsx(workbook, target)
    return target


# -- the window's own session --------------------------------------------------


def test_an_editor_window_has_a_session_for_its_document(ledger: Any) -> None:
    """The kind comes from the editor, the model and history from the window."""
    session = ledger.ensure_session()

    assert session is not None
    assert session.kind == "spreadsheet"
    assert session.model is ledger.workbook
    assert session.history is ledger.undo_service()
    assert session.window is ledger


def test_the_session_is_created_once(ledger: Any) -> None:
    assert ledger.ensure_session() is ledger.ensure_session()
    assert ledger.session_id == ledger.ensure_session().session_id


def test_the_session_is_registered_so_an_agent_can_find_it(ledger: Any) -> None:
    from atboffice.control.session import get_session_manager

    session = ledger.ensure_session()
    assert get_session_manager().get(session.session_id) is session


def test_the_session_follows_the_window_to_its_file(ledger: Any, tmp_path: Path) -> None:
    """Opening a file points the existing session at it, rather than making a second one."""
    first = ledger.ensure_session().session_id
    target = _workbook(tmp_path)

    assert ledger.open_file(target) is True
    session = ledger.ensure_session()

    assert session.session_id == first
    assert session.path == target.resolve()
    assert session.model is ledger.workbook


def test_the_session_follows_a_save_as(ledger: Any, tmp_path: Path) -> None:
    target = tmp_path / "saved.xlsx"
    assert ledger.save_file(target) is True
    assert ledger.ensure_session().path == target.resolve()


def test_an_agent_edit_lands_in_the_window_history(ledger: Any) -> None:
    """One history: what an agent pushes is what the window's Ctrl+Z undoes."""
    from dataclasses import dataclass

    from atboffice.control.commands import CommandBus, CommandRegistry, CommandSpec
    from atboffice.control.session import ORIGIN_AGENT, get_session_manager

    @dataclass
    class CellParams:
        row: int = 0
        column: int = 0
        value: str = ""

    def _set(session: Any, params: CellParams) -> dict[str, Any]:
        sheet = session.model.sheets[0]
        before = sheet.get_cell_value(params.row, params.column)
        sheet.set_cell_value(params.row, params.column, params.value)
        session.history.record(
            "设置单元格",
            lambda: sheet.set_cell_value(params.row, params.column, before),
            lambda: sheet.set_cell_value(params.row, params.column, params.value),
        )
        return {"value": params.value}

    registry = CommandRegistry()
    registry.register(
        CommandSpec(
            name="ledger.cell.set_value",
            label="设置单元格",
            run=_set,
            params_model=CellParams,
            kind="spreadsheet",
            scope="cells",
        )
    )
    session = ledger.ensure_session()
    bus = CommandBus(registry, get_session_manager())

    result = bus.execute(
        session.session_id,
        "ledger.cell.set_value",
        {"row": 2, "column": 1, "value": "由助手写入"},
        origin=ORIGIN_AGENT,
    )

    assert result.ok is True
    assert ledger.workbook.sheets[0].get_cell_value(2, 1) == "由助手写入"
    history = ledger.undo_service()
    assert history.origins("undo")[0] == ORIGIN_AGENT

    ledger.undo()

    assert ledger.workbook.sheets[0].get_cell_value(2, 1) in (None, "")


def test_a_command_flushes_the_cell_editor_first(ledger: Any) -> None:
    """The person's half-typed cell goes into the model before an agent edits it."""
    flushed: list[int] = []
    ledger.flush_pending_edits = lambda: flushed.append(1)  # type: ignore[method-assign]
    session = ledger.ensure_session()

    session.flush_before_command()

    assert flushed == [1]


def test_closing_the_window_closes_the_session(ledger: Any) -> None:
    """An agent must see a closed document as closed."""
    from atboffice.control.session import get_session_manager

    session = ledger.ensure_session()
    ledger.set_modified(False)
    ledger.close()

    assert get_session_manager().get(session.session_id) is None
    assert session.closed is True


# -- the window manager --------------------------------------------------------


def test_find_window_for_path_answers_from_the_session(ledger: Any, tmp_path: Path) -> None:
    target = _workbook(tmp_path)
    assert ledger.open_file(target) is True
    ledger.ensure_session()

    manager = WindowManager()
    assert manager.find_window_for_path(target) is ledger


def test_find_session_for_path_sees_a_headless_session(tmp_path: Path) -> None:
    """A document an agent opened with no window is still 'already open'."""
    from atboffice.control.session import get_session_manager

    target = _workbook(tmp_path)
    session = get_session_manager().create(kind="spreadsheet", path=target)

    manager = WindowManager()
    assert manager.find_session_for_path(target) is session
    assert manager.find_window_for_path(target) is None


def test_a_headless_session_can_be_shown_in_a_window(qtbot: Any, tmp_path: Path) -> None:
    """show_document attaches a window to the session's own model."""
    from atboffice.control.runtime import open_headless_session
    from atboffice.control.session import get_session_manager

    target = _workbook(tmp_path)
    session = open_headless_session(target, sessions=get_session_manager())
    session.model.sheets[0].set_cell_value(1, 1, "headless")

    manager = WindowManager()
    win = manager.open_session_window(session)
    qtbot.addWidget(win)
    try:
        assert session.window is win
        assert win.workbook is session.model
        assert win.workbook.sheets[0].get_cell_value(1, 1) == "headless"
        assert win.current_file_path == target.resolve()
        assert win.session_id == session.session_id
    finally:
        win.set_modified(False)
        win.close()


def test_showing_a_session_twice_activates_the_window(qtbot: Any, tmp_path: Path) -> None:
    from atboffice.control.runtime import open_headless_session
    from atboffice.control.session import get_session_manager

    session = open_headless_session(_workbook(tmp_path), sessions=get_session_manager())
    manager = WindowManager()
    first = manager.open_session_window(session)
    qtbot.addWidget(first)
    try:
        assert manager.open_session_window(session) is first
    finally:
        first.set_modified(False)
        first.close()


def test_an_editor_that_cannot_adopt_a_model_says_so(qtbot: Any) -> None:
    """Quire and Lectern migrate in their own epics; until then this is explicit."""
    from atboffice.control.session import get_session_manager

    session = get_session_manager().create(kind="writer", model=object())
    manager = WindowManager()
    with pytest.raises(RuntimeError, match="cannot yet show"):
        manager.open_session_window(session)


def test_an_unknown_kind_has_no_window(qtbot: Any) -> None:
    from atboffice.control.session import get_session_manager

    session = get_session_manager().create(kind="pdf", model=object())
    manager = WindowManager()
    with pytest.raises(RuntimeError, match="No editor window"):
        manager.open_session_window(session)


def test_the_session_registry_and_the_window_manager_agree_on_paths(tmp_path: Path) -> None:
    """One normalisation, so '.' and symlinked spellings resolve to one document."""
    from atboffice.control.session import session_path_key

    target = _workbook(tmp_path)
    spelled = tmp_path / "." / target.name
    assert session_path_key(spelled) == WindowManager._path_key(target)


def test_a_second_session_manager_does_not_see_the_window(ledger: Any) -> None:
    """Sessions live in one registry; a private one is empty by construction."""
    ledger.ensure_session()
    assert len(SessionManager()) == 0


def test_a_destroyed_window_does_not_block_showing_the_session(qtbot: Any, tmp_path: Path) -> None:
    """A window that went away without closing must not strand the document."""
    import shiboken6
    from PySide6.QtWidgets import QWidget

    from atboffice.control.runtime import open_headless_session
    from atboffice.control.session import get_session_manager

    session = open_headless_session(_workbook(tmp_path), sessions=get_session_manager())
    ghost = QWidget()
    session.attach_window(ghost)
    shiboken6.delete(ghost)

    manager = WindowManager()
    assert manager.find_window_for_path(session.path) is None

    window = manager.open_session_window(session)
    qtbot.addWidget(window)
    try:
        assert window.workbook is session.model
        assert session.window is window
    finally:
        window.set_modified(False)
        window.close()
