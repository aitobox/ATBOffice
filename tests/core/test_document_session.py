# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Control-layer document sessions: revisions, observers, flush hooks, and the registry."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.control.session import (
    ORIGIN_AGENT,
    ORIGIN_SCRIPT,
    ORIGIN_UI,
    ChangeEvent,
    DocumentSession,
    SessionManager,
    StaleRevisionError,
    get_session_manager,
    reset_session_manager,
    session_path_key,
)


@pytest.fixture
def manager() -> SessionManager:
    """An empty session registry, isolated from the process-wide one."""
    return SessionManager()


def _events(session: DocumentSession) -> list[ChangeEvent]:
    """Collect every change event a session emits."""
    seen: list[ChangeEvent] = []
    session.add_observer(seen.append)
    return seen


# -- creation and identity ----------------------------------------------------


def test_a_headless_session_needs_no_window() -> None:
    """A session exists without any GUI at all; that is what headless mode is."""
    session = DocumentSession(kind="spreadsheet")
    assert session.has_window is False
    assert session.window is None
    assert session.revision == 0
    assert session.dirty is False
    assert session.closed is False


def test_each_session_gets_its_own_id() -> None:
    """Ids are generated, so two untitled documents never collide."""
    first = DocumentSession(kind="writer")
    second = DocumentSession(kind="writer")
    assert first.session_id != second.session_id
    assert DocumentSession(kind="writer", session_id="fixed").session_id == "fixed"


def test_repr_names_the_file_and_revision(tmp_path: Path) -> None:
    """A session prints usefully in a log line."""
    session = DocumentSession(kind="spreadsheet", path=tmp_path / "book.xlsx")
    assert "book.xlsx" in repr(session)
    assert "spreadsheet" in repr(session)
    assert "rev=0" in repr(session)
    assert "<unsaved>" in repr(DocumentSession(kind="writer"))


def test_path_key_normalises_the_same_file_spelled_differently(tmp_path: Path) -> None:
    """``./book.xlsx`` and an absolute path are one file."""
    target = tmp_path / "book.xlsx"
    target.write_bytes(b"x")
    assert session_path_key(target) == session_path_key(tmp_path / "." / "book.xlsx")
    assert DocumentSession(kind="spreadsheet").path_key is None


def test_path_key_matches_the_window_manager_key(tmp_path: Path) -> None:
    """The session list and the window list must agree on file identity."""
    from atboffice.core.window_manager import WindowManager

    target = tmp_path / "book.xlsx"
    target.write_bytes(b"x")
    assert session_path_key(target) == WindowManager._path_key(target)


def test_set_path_moves_the_session_to_another_file(tmp_path: Path) -> None:
    """Save As repoints the session, so duplicate-open checks follow it."""
    session = DocumentSession(kind="writer", path=tmp_path / "a.docx")
    session.set_path(tmp_path / "b.docx")
    assert session.path == tmp_path / "b.docx"
    session.set_path(None)
    assert session.path_key is None


# -- revisions ------------------------------------------------------------


def test_commit_increments_the_revision_and_marks_the_document_dirty() -> None:
    """One committed change, one revision."""
    session = DocumentSession(kind="spreadsheet")
    event = session.commit("cells", detail={"range": "A1"}, origin=ORIGIN_UI)
    assert session.revision == 1
    assert session.dirty is True
    assert event.revision == 1
    assert event.scope == "cells"
    assert event.detail == {"range": "A1"}
    assert event.origin == ORIGIN_UI
    assert event.session_id == session.session_id


def test_commit_can_leave_the_document_clean() -> None:
    """A change that is not an edit (a selection move) does not dirty the file."""
    session = DocumentSession(kind="spreadsheet")
    session.commit("selection", dirty=False)
    assert session.revision == 1
    assert session.dirty is False


def test_check_revision_accepts_a_matching_token() -> None:
    """The common case: nobody edited the document in between."""
    session = DocumentSession(kind="writer")
    session.check_revision(None)
    session.check_revision(0)
    session.commit("text")
    session.check_revision(1)


def test_check_revision_rejects_a_stale_token() -> None:
    """An agent working from an old revision is told the current one."""
    session = DocumentSession(kind="writer")
    session.commit("text")
    session.commit("text")
    with pytest.raises(StaleRevisionError) as excinfo:
        session.check_revision(1)
    assert excinfo.value.expected == 1
    assert excinfo.value.current == 2
    assert "2" in str(excinfo.value)


def test_change_event_records_who_made_the_change() -> None:
    """A view can tell an agent's edit from the person's."""
    session = DocumentSession(kind="spreadsheet")
    seen = _events(session)
    session.commit("cells", origin=ORIGIN_UI)
    session.commit("cells", origin=ORIGIN_AGENT)
    session.commit("cells", origin=ORIGIN_SCRIPT)
    assert [event.origin for event in seen] == [ORIGIN_UI, ORIGIN_AGENT, ORIGIN_SCRIPT]


def test_change_event_detail_is_copied_not_shared() -> None:
    """A caller mutating its dict afterwards cannot rewrite history."""
    session = DocumentSession(kind="spreadsheet")
    seen = _events(session)
    detail = {"range": "A1"}
    session.commit("cells", detail=detail)
    detail["range"] = "ZZ99"
    assert seen[0].detail == {"range": "A1"}


def test_change_event_is_immutable() -> None:
    """An observer cannot rewrite the event the next observer will see."""
    event = ChangeEvent(scope="cells")
    with pytest.raises(Exception):
        event.scope = "slides"  # type: ignore[misc]


# -- observers ------------------------------------------------------------


def test_observers_receive_every_committed_change() -> None:
    """Attached views repaint from these."""
    session = DocumentSession(kind="spreadsheet")
    first = _events(session)
    second = _events(session)
    session.commit("cells")
    assert len(first) == 1
    assert len(second) == 1
    assert len(session.observers) == 2


def test_add_observer_returns_a_remover() -> None:
    """A window unsubscribes when it closes without needing the function again."""
    session = DocumentSession(kind="spreadsheet")
    seen: list[ChangeEvent] = []
    stop = session.add_observer(seen.append)
    session.commit("cells")
    stop()
    session.commit("cells")
    assert len(seen) == 1
    assert session.observers == []


def test_remove_observer_ignores_one_that_was_never_added() -> None:
    """Closing twice must not raise."""
    session = DocumentSession(kind="spreadsheet")
    session.remove_observer(lambda event: None)


def test_a_failing_observer_is_logged_and_the_others_still_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One broken view must not stop the document from updating elsewhere."""
    session = DocumentSession(kind="spreadsheet")

    def boom(event: ChangeEvent) -> None:
        raise RuntimeError("view is broken")

    session.add_observer(boom)
    seen = _events(session)
    session.commit("cells")
    assert len(seen) == 1
    assert "Change observer failed" in caplog.text


def test_an_observer_added_during_notification_is_not_called_for_that_event() -> None:
    """Iterating a snapshot keeps notification from running away."""
    session = DocumentSession(kind="spreadsheet")
    late: list[ChangeEvent] = []

    def add_another(event: ChangeEvent) -> None:
        session.add_observer(late.append)

    session.add_observer(add_another)
    session.commit("cells")
    assert late == []
    session.commit("cells")
    assert len(late) == 1


# -- before_command flush hooks ---------------------------------------------


def test_before_command_hooks_run_in_order() -> None:
    """A window flushes its in-place editor before any command touches the model."""
    session = DocumentSession(kind="spreadsheet")
    calls: list[str] = []
    session.add_before_command_hook(lambda s: calls.append("first"))
    session.add_before_command_hook(lambda s: calls.append("second"))
    session.flush_before_command()
    assert calls == ["first", "second"]


def test_before_command_hook_receives_the_session() -> None:
    """The hook is given the session so one function can serve several."""
    session = DocumentSession(kind="spreadsheet")
    seen: list[DocumentSession] = []
    session.add_before_command_hook(seen.append)
    session.flush_before_command()
    assert seen == [session]


def test_add_before_command_hook_returns_a_remover() -> None:
    """A window detaching stops flushing."""
    session = DocumentSession(kind="spreadsheet")
    calls: list[int] = []
    stop = session.add_before_command_hook(lambda s: calls.append(1))
    session.flush_before_command()
    stop()
    stop()  # removing twice must not raise
    session.flush_before_command()
    assert calls == [1]
    assert session.before_command_hooks == []


def test_a_failing_flush_hook_is_logged_and_does_not_block_the_command(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A broken editor flush must not make every agent command fail."""
    session = DocumentSession(kind="spreadsheet")

    def boom(s: DocumentSession) -> None:
        raise RuntimeError("editor is broken")

    session.add_before_command_hook(boom)
    calls: list[int] = []
    session.add_before_command_hook(lambda s: calls.append(1))
    session.flush_before_command()
    assert calls == [1]
    assert "before_command hook failed" in caplog.text


# -- window attachment -------------------------------------------------------


def test_a_window_can_be_attached_and_detached() -> None:
    """``show_document`` attaches; closing the window leaves the session headless."""
    session = DocumentSession(kind="spreadsheet")
    window = object()
    session.attach_window(window)
    assert session.has_window is True
    assert session.window is window
    session.detach_window()
    assert session.has_window is False


def test_attaching_the_same_window_twice_is_harmless() -> None:
    """Re-attaching the window already showing the session is a no-op."""
    session = DocumentSession(kind="spreadsheet")
    window = object()
    session.attach_window(window)
    session.attach_window(window)
    assert session.window is window


def test_a_session_refuses_a_second_window() -> None:
    """At most one window per session keeps the single-writer rule meaningful."""
    session = DocumentSession(kind="spreadsheet")
    session.attach_window(object())
    with pytest.raises(RuntimeError, match="already has a window"):
        session.attach_window(object())


def test_detaching_another_window_leaves_the_attachment_alone() -> None:
    """A stale close from a window that moved on must not orphan the session."""
    session = DocumentSession(kind="spreadsheet")
    window = object()
    session.attach_window(window)
    session.detach_window(object())
    assert session.window is window


# -- saving and closing -------------------------------------------------------


def test_mark_saved_clears_dirty_and_the_history_clean_point() -> None:
    """Saving makes the current undo position the saved one."""
    from atboffice.core.undo import UndoService

    history = UndoService()
    session = DocumentSession(kind="spreadsheet", history=history)
    history.record("编辑", lambda: None, lambda: None)
    session.commit("cells")
    assert session.dirty is True
    assert history.is_clean() is False

    session.mark_saved()
    assert session.dirty is False
    assert history.is_clean() is True


def test_mark_saved_works_without_a_history() -> None:
    """A session whose editor has no shared history still saves."""
    session = DocumentSession(kind="writer")
    session.commit("text")
    session.mark_saved()
    assert session.dirty is False


def test_the_session_owns_a_history_of_its_own() -> None:
    """One bounded history per document, created when something first needs it."""
    session = DocumentSession(kind="writer")
    assert session.has_history is False
    history = session.history
    assert session.has_history is True
    assert session.history is history


def test_history_can_be_assigned_after_the_session_exists() -> None:
    """A window that already built a history hands it to the session."""
    from atboffice.core.undo import UndoService

    session = DocumentSession(kind="writer")
    history = UndoService()
    session.history = history
    assert session.history is history


def test_close_releases_the_window_observers_and_hooks() -> None:
    """A closed session holds on to nothing."""
    session = DocumentSession(kind="spreadsheet")
    session.attach_window(object())
    session.add_observer(lambda event: None)
    session.add_before_command_hook(lambda s: None)
    session.close()
    assert session.closed is True
    assert session.window is None
    assert session.observers == []
    assert session.before_command_hooks == []
    session.close()  # closing twice must not raise


# -- the session registry ------------------------------------------------------


def test_create_registers_the_new_session(manager: SessionManager) -> None:
    """Opening a document puts it on the list MCP and the GUI both read."""
    session = manager.create(kind="spreadsheet", model=["sheet"], path=Path("book.xlsx"))
    assert manager.get(session.session_id) is session
    assert manager.sessions == [session]
    assert len(manager) == 1
    assert list(manager) == [session]
    assert session.model == ["sheet"]


def test_get_returns_none_and_require_raises_for_an_unknown_id(
    manager: SessionManager,
) -> None:
    """MCP needs to tell "no such session" from "the session is empty"."""
    assert manager.get("nope") is None
    with pytest.raises(KeyError):
        manager.require("nope")


def test_add_refuses_a_duplicate_id(manager: SessionManager) -> None:
    """Two sessions under one id would make ``execute_command`` ambiguous."""
    manager.create(kind="writer", session_id="same")
    with pytest.raises(ValueError, match="already registered"):
        manager.add(DocumentSession(kind="writer", session_id="same"))


def test_adding_the_same_session_twice_is_idempotent(manager: SessionManager) -> None:
    """Re-registering a session the manager already holds changes nothing."""
    session = manager.create(kind="writer")
    manager.add(session)
    assert len(manager) == 1


def test_find_by_path_resolves_a_duplicate_open(manager: SessionManager, tmp_path: Path) -> None:
    """Opening an open file finds its session, however the path was spelled."""
    target = tmp_path / "book.xlsx"
    target.write_bytes(b"x")
    session = manager.create(kind="spreadsheet", path=target)
    assert manager.find_by_path(target) is session
    assert manager.find_by_path(tmp_path / "." / "book.xlsx") is session
    assert manager.find_by_path(tmp_path / "other.xlsx") is None
    assert manager.find_by_path("") is None


def test_find_by_path_ignores_unsaved_documents(manager: SessionManager) -> None:
    """Two untitled documents are not the same document."""
    manager.create(kind="writer")
    manager.create(kind="writer")
    assert manager.find_by_path(Path("untitled.docx")) is None


def test_find_by_window_locates_the_session_a_window_shows(
    manager: SessionManager,
) -> None:
    """A window asks which session it is attached to."""
    window = object()
    session = manager.create(kind="spreadsheet")
    session.attach_window(window)
    assert manager.find_by_window(window) is session
    assert manager.find_by_window(object()) is None


def test_close_removes_and_closes_the_session(manager: SessionManager) -> None:
    """Closing a document frees it from the registry."""
    session = manager.create(kind="writer")
    assert manager.close(session.session_id) is True
    assert session.closed is True
    assert manager.get(session.session_id) is None
    assert manager.close(session.session_id) is False


def test_close_all_empties_the_registry(manager: SessionManager) -> None:
    """Shutting down closes every open document."""
    sessions = [manager.create(kind="writer") for _ in range(3)]
    manager.close_all()
    assert len(manager) == 0
    assert all(session.closed for session in sessions)


def test_get_session_manager_is_a_singleton() -> None:
    """The GUI and MCP share one registry, or they would disagree."""
    try:
        assert get_session_manager() is get_session_manager()
    finally:
        reset_session_manager()


def test_reset_session_manager_closes_what_it_replaces() -> None:
    """Tests can start from an empty registry without leaking sessions."""
    first = get_session_manager()
    session = first.create(kind="writer")
    second = reset_session_manager()
    try:
        assert second is not first
        assert session.closed is True
        assert len(second) == 0
    finally:
        reset_session_manager()


# -- layer boundary -----------------------------------------------------------


def test_control_layer_imports_no_widgets() -> None:
    """A session must work with no GUI toolkit widgets anywhere in sight."""
    from tests.architecture.layer_rules import LayerRule, check_rule

    rule = LayerRule(
        layer="Control",
        package="atboffice.control",
        forbidden=("PySide6.QtWidgets", "atboffice.ui"),
    )
    violations = check_rule(rule)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_a_session_survives_without_a_qapplication() -> None:
    """Creating and committing to a session touches no Qt application object."""
    import subprocess
    import sys

    code = (
        "from atboffice.control.session import DocumentSession;"
        "s = DocumentSession(kind='spreadsheet');"
        "s.commit('cells');"
        "print(s.revision)"
    )
    import os

    env: dict[str, Any] = {"PATH": "/usr/bin:/bin", "PYTHONPATH": "src"}
    # Python finds the home directory through these, and Windows needs SYSTEMROOT to
    # start a process; none of them brings a Qt application along.
    for name in ("HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "SYSTEMROOT"):
        if name in os.environ:
            env[name] = os.environ[name]
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=str(Path(__file__).resolve().parents[2]),
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "1"
