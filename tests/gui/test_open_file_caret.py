# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The text caret after a file is opened, in the three editors (#1342)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from atboffice.modules.presentation.models.presentation import Presentation, Shape
from atboffice.modules.presentation.models.text import Paragraph as SlideParagraph
from atboffice.modules.presentation.models.text import TextBody, TextRun
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow

WINDOWS = {"txt": QuireWindow, "csv": LedgerWindow, "pptx": LecternWindow}


def _write(path: Path, lines: int = 3) -> Path:
    """A small document of the kind ``path`` names."""
    if path.suffix == ".pptx":
        from atboffice.modules.presentation.io.adapters import write_presentation

        deck = Presentation.create_new()
        body = TextBody(paragraphs=[SlideParagraph(runs=[TextRun(text="Caret")])])
        deck.slides[0].shapes.append(Shape(id="box", x=60, y=60, w=300, h=80, text=body))
        write_presentation(deck, path)
    else:
        path.write_text("\n".join(f"line {i}" for i in range(lines)), encoding="utf-8")
    return path


def _show(qtbot: Any, win: Any) -> Any:
    qtbot.addWidget(win)
    win.resize(1000, 700)
    win.show()
    win.activateWindow()
    qtbot.waitUntil(lambda: win.document_widget().hasFocus())
    return win


def _blinks(qtbot: Any, widget: QWidget) -> None:
    """Wait until ``widget`` has been painted in two ways: with the caret and without."""
    frames: list[Any] = []

    def seen_both() -> bool:
        frame = widget.grab().toImage()
        if all(frame != other for other in frames):
            frames.append(frame)
        return len(frames) > 1

    qtbot.waitUntil(seen_both, timeout=5000)


@pytest.fixture
def fast_blink() -> Any:
    """Qt's own carets blink quickly, so that a test need not wait for them."""
    before = QApplication.cursorFlashTime()
    QApplication.setCursorFlashTime(100)
    yield
    QApplication.setCursorFlashTime(before)


@pytest.mark.parametrize("ext", list(WINDOWS))
def test_opening_takes_the_keyboard_from_a_toolbar_box(qtbot: Any, tmp_path: Path, ext: str):
    win = _show(qtbot, WINDOWS[ext]())
    box = QLineEdit(win)
    box.show()
    box.setFocus()
    assert box.hasFocus()

    assert win.open_file(_write(tmp_path / f"a.{ext}"))

    assert win.document_widget().hasFocus()
    assert not win.is_modified


@pytest.mark.parametrize("ext", list(WINDOWS))
def test_opening_activates_the_window(qtbot: Any, tmp_path: Path, ext: str):
    """Keys still reach an inactive window, but no editor draws a caret in it."""
    win = _show(qtbot, WINDOWS[ext]())
    other = QWidget()
    qtbot.addWidget(other)
    other.show()
    other.activateWindow()
    qtbot.waitUntil(lambda: not win.isActiveWindow())

    assert win.open_file(_write(tmp_path / f"a.{ext}"))

    qtbot.waitUntil(lambda: win.isActiveWindow() and win.document_widget().hasFocus())


def test_a_hidden_window_stays_hidden_and_inactive(
    qtbot: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    win = QuireWindow()
    qtbot.addWidget(win)
    calls: list[str] = []
    monkeypatch.setattr(win, "activateWindow", lambda: calls.append("activate"))
    assert win.open_file(_write(tmp_path / "a.txt"))
    assert not calls and not win.isVisible()


def test_quire_caret_blinks_after_open_and_while_typing(qtbot: Any, tmp_path: Path):
    win = _show(qtbot, QuireWindow())
    canvas = win.writer_view.canvas_view
    canvas.controller.caret_visible = False

    assert win.open_file(_write(tmp_path / "a.txt"))
    assert canvas.controller.caret_visible
    assert canvas.controller._blink_timer.isActive()
    _blinks(qtbot, canvas.viewport())

    canvas.controller.caret_visible = False
    qtbot.keyClicks(canvas, "x")
    assert canvas.controller.caret_visible
    _blinks(qtbot, canvas.viewport())


def test_quire_shows_the_start_of_the_next_document(qtbot: Any, tmp_path: Path):
    win = _show(qtbot, QuireWindow())
    canvas = win.writer_view.canvas_view
    assert win.open_file(_write(tmp_path / "a.txt", 300))
    qtbot.keyClick(canvas, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    assert canvas.verticalScrollBar().value() > 1000

    assert win.open_file(_write(tmp_path / "b.txt", 300))

    assert canvas.verticalScrollBar().value() == 0
    assert canvas.viewport().rect().contains(canvas._caret_viewport_rect().center())


@pytest.mark.usefixtures("fast_blink")
def test_ledger_carets_blink_after_open(qtbot: Any, tmp_path: Path):
    win = _show(qtbot, LedgerWindow())
    assert win.open_file(_write(tmp_path / "a.csv"))
    editing = win.spreadsheet_view.editor_controller

    editing.begin_edit(0, 0)
    assert editing.in_cell_editor.hasFocus()
    _blinks(qtbot, editing.in_cell_editor)

    line = editing.formula_bar.formula_input
    line.setFocus()
    _blinks(qtbot, line)
    editing.cancel()


@pytest.mark.usefixtures("fast_blink")
def test_lectern_caret_blinks_after_open(qtbot: Any, tmp_path: Path):
    win = _show(qtbot, LecternWindow())
    assert win.open_file(_write(tmp_path / "a.pptx"))
    canvas = win.presentation_view.workspace.canvas_view
    find: Callable[[], Any] = lambda: next(  # noqa: E731
        item
        for item in canvas.scene().items()
        if hasattr(item, "start_text_editing")
        and item.model.text
        and any(run.text == "Caret" for par in item.model.text.paragraphs for run in par.runs)
    )
    editor = find().start_text_editing()
    assert editor.hasFocus()
    _blinks(qtbot, canvas.viewport())
    editor.commit_and_finish()
