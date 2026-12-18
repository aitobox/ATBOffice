# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""LecternSession: one synchronous undo step per edit, shared with the window (#707)."""

from __future__ import annotations

import pytest

from atboffice.control.session import SessionManager, session_class_for
from atboffice.core.undo import UndoService
from atboffice.modules.presentation.commands.history import (
    DeckRecorder,
    snapshot_presentation,
)
from atboffice.modules.presentation.commands.session import (
    LecternSession,
    PresentationSelection,
)
from atboffice.modules.presentation.models.presentation import Presentation


def test_the_session_manager_makes_lectern_sessions_for_presentations() -> None:
    assert session_class_for("presentation") is LecternSession
    session = SessionManager().create(kind="presentation")
    assert isinstance(session, LecternSession)
    assert isinstance(session.presentation, Presentation)
    assert isinstance(session.selection, PresentationSelection)
    assert session.current_slide is session.presentation.slides[0]


def test_a_headless_edit_is_one_undo_step_that_undoes_and_redoes(qapp) -> None:
    session = LecternSession(model=Presentation.create_new(title="Deck"))
    with session.edit(kind="new_slide") as pres:
        pres.add_slide("text")
        pres.add_slide("text")
    history = session.history
    assert history.stack.count() == 1
    assert len(session.presentation.slides) == 3

    history.undo()
    assert len(session.presentation.slides) == 1
    history.redo()
    assert len(session.presentation.slides) == 3

    # The live deck is a copy: editing it does not change the recorded state.
    session.presentation.slides.pop()
    history.undo()
    assert len(session.presentation.slides) == 1


def test_an_edit_that_changes_nothing_records_nothing(qapp) -> None:
    session = LecternSession()
    with session.edit(kind="canvas"):
        pass
    assert session.history.stack.count() == 0


def test_a_failed_edit_puts_the_deck_back_and_records_nothing(qapp) -> None:
    session = LecternSession()
    with pytest.raises(RuntimeError), session.edit(kind="new_slide") as pres:
        pres.add_slide("text")
        raise RuntimeError("boom")
    assert len(session.presentation.slides) == 1
    assert session.history.stack.count() == 0


def test_consecutive_notes_edits_merge_and_other_kinds_do_not(qapp) -> None:
    session = LecternSession()
    for text in ("H", "He", "Hel"):
        with session.edit(kind="notes") as pres:
            pres.slides[0].notes = text
    assert session.history.stack.count() == 1
    with session.edit(kind="new_slide") as pres:
        pres.add_slide("text")
    assert session.history.stack.count() == 2
    session.history.undo()
    session.history.undo()
    assert session.presentation.slides[0].notes == ""


def test_the_recorder_shares_the_source_package_and_starts_over_for_a_new_deck(qapp) -> None:
    pres = Presentation.create_new()
    package = object()
    pres.props["_source_package"] = package
    assert snapshot_presentation(pres).props["_source_package"] is package

    service = UndoService()
    restored: list[object] = []
    recorder = DeckRecorder(lambda state: restored.append(state) or state)
    recorder.reset(pres)
    other = Presentation.create_new()
    other.add_slide("text")
    assert recorder.record(service, other) is False  # a new deck: new baseline
    assert recorder.source is other
    other.add_slide("text")
    assert recorder.record(service, other, kind="new_slide") is True
    service.undo()
    assert restored and len(restored[0].slides) == 2


def test_a_window_binds_its_session_to_its_own_history(qtbot, qapp) -> None:
    from atboffice.ui.shell.lectern_window import LecternWindow

    win = LecternWindow()
    qtbot.addWidget(win)
    qapp.processEvents()
    session = win.ensure_session()
    assert isinstance(session, LecternSession)
    assert session.view_host is win.history
    assert session.presentation is win.presentation
    assert session.history is win.history.service

    ws = win.presentation_view.workspace
    before = len(win.presentation.slides)
    with session.edit(kind="new_slide") as pres:
        pres.add_slide("text")
    session.selection.slide_index = before
    session.commit("slides", origin="agent")
    assert ws.thumbnail_list.count() == before + 1
    assert ws.current_slide_index == before
    assert win.history.service.stack.count() == 1

    win.history.service.undo()
    qapp.processEvents()
    assert len(win.presentation.slides) == before
    assert ws.thumbnail_list.count() == before
    assert session.presentation is win.presentation


def test_a_pending_interactive_edit_is_its_own_step_before_a_command(qtbot, qapp) -> None:
    from atboffice.ui.shell.lectern_window import LecternWindow

    win = LecternWindow()
    qtbot.addWidget(win)
    qapp.processEvents()
    session = win.ensure_session()
    win.presentation.slides[0].notes = "typed by the person"
    win.history.note_edit("notes")
    assert win.history._pending is True

    session.flush_before_command()
    assert win.history.service.stack.count() == 1
    with session.edit(kind="new_slide") as pres:
        pres.add_slide("text")
    assert win.history.service.stack.count() == 2
    win.history.service.undo()
    assert win.presentation.slides[0].notes == "typed by the person"
    win.history.service.undo()
    assert win.presentation.slides[0].notes == ""


def test_an_unbound_session_keeps_the_last_deck_and_records_on_its_own(qtbot, qapp) -> None:
    from atboffice.ui.shell.lectern_window import LecternWindow

    win = LecternWindow()
    qtbot.addWidget(win)
    qapp.processEvents()
    session = win.ensure_session()
    deck = win.presentation
    session.detach_window(win)
    assert session.view_host is None
    assert session.presentation is deck
    with session.edit(kind="new_slide") as pres:
        pres.add_slide("text")
    assert session.history.stack.count() == 1
