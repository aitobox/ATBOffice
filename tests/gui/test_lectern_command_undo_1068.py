# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""One Lectern command is one undo step, and direct edits keep theirs (#1068)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from atboffice.control.commands import get_command_bus
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def window(qtbot: Any) -> Iterator[LecternWindow]:
    win = LecternWindow()
    qtbot.addWidget(win)
    yield win
    win.set_modified(False)
    win.close()


def _steps(window: LecternWindow) -> list[tuple[str, str]]:
    window.history.flush()
    return [(s["label"], s["origin"]) for s in window.undo_service().steps("undo")]


@pytest.mark.parametrize("origin", ["ui", "agent"])
def test_drawing_a_new_slide_adds_no_step_of_its_own(window: LecternWindow, origin: str) -> None:
    """The styles a slide's text inherits are filled in while it is drawn."""
    slides = len(window.presentation.slides)
    if origin == "ui":
        window.run_command("lectern.slide.add")
    else:
        session = window.ensure_session()
        get_command_bus().execute(session.session_id, "lectern.slide.add", {}, origin="agent")
    assert _steps(window) == [("新幻灯片", origin)]

    window.undo()
    assert len(window.presentation.slides) == slides
    assert _steps(window) == []


def test_an_edit_recorded_after_the_redraw_is_still_undoable(window: LecternWindow) -> None:
    """Record > Clear changes the deck, redraws it, and only then reports the edit."""
    from atboffice.ui.shell.lectern_deck_tools import clear_recording

    window.presentation.slides[0].transition.after = 5.0
    window.history.reset()
    clear_recording(window, "timings", everything=True)
    assert window.presentation.slides[0].transition.after is None
    assert len(_steps(window)) == 1

    window.undo()
    assert window.presentation.slides[0].transition.after == 5.0
