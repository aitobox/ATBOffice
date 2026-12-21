# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Typing goes through ``quire.text.insert`` and still undoes a word at a time (#700)."""

from __future__ import annotations

import gc
import time

import pytest

from atboffice.control.commands import ERROR_INVALID_PARAMS
from atboffice.modules.writer.models.document import Paragraph, TextItem, plain_text
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.revision import set_tracking
from tests.writer.quire_command_helpers import Quire, make_document


def _type(q: Quire, text: str) -> None:
    for ch in text:
        q.ok("quire.text.insert", text=ch)


def test_headless_typing_merges_by_word() -> None:
    q = Quire("")
    _type(q, "hello brave world")
    assert q.texts() == ["hello brave world"]
    assert q.session.revision == len("hello brave world")
    undone = []
    while q.session.history.can_undo():
        q.undo()
        undone.append(q.texts()[0])
    assert undone == ["hello brave ", "hello ", ""]
    while q.session.history.can_redo():
        q.redo()
    assert q.texts() == ["hello brave world"]


def test_typing_replaces_the_selection_and_a_range() -> None:
    q = Quire("abcdef")
    para = q.doc.main.blocks[0]
    q.session.set_selection(DocPos(para.id, 1), DocPos(para.id, 3))
    data = q.ok("quire.text.insert", text="X")
    assert q.texts() == ["aXdef"] and data["caret"] == [0, 2]
    q.ok("quire.text.insert", text="Y", range={"start": [0, 0], "end": [0, 1]})
    assert q.texts() == ["YXdef"]


def test_typing_refuses_line_breaks_and_tabs() -> None:
    q = Quire("abc")
    for bad in ("a\nb", "a\tb", ""):
        assert q.error("quire.text.insert", text=bad)["code"] == ERROR_INVALID_PARAMS
    assert q.texts() == ["abc"]


def test_tracked_typing_is_marked_inserted() -> None:
    q = Quire("abc")
    set_tracking(q.doc, True)
    q.session.set_selection(DocPos(q.doc.main.blocks[0].id, 3))
    _type(q, "de")
    runs = [r for r in q.doc.main.blocks[0].runs if isinstance(r, TextItem) and r.r_pr.ins]
    assert "".join(r.text for r in runs) == "de"


# -- in the window ------------------------------------------------------------------


@pytest.fixture
def quire_window(qtbot):
    from atboffice.ui.shell.quire_window import QuireWindow

    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1000, 700)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _bound(win, *lines: str):
    canvas = win.writer_view.canvas_view
    canvas.set_document(make_document(*lines))
    session = win.ensure_session()
    assert canvas.controller.text_sink is not None
    canvas.setFocus()
    return canvas, session


def test_keyboard_typing_goes_through_the_command(quire_window, qtbot) -> None:
    canvas, session = _bound(quire_window, "")
    commands: list[str] = []
    session.add_observer(lambda change: commands.append(change.detail.get("command", "")))
    qtbot.keyClicks(canvas, "hello world")
    assert plain_text(canvas.doc.main.blocks[0]) == "hello world"
    assert commands == ["quire.text.insert"] * len("hello world")
    undo = quire_window.undo_service()
    undo.undo()
    assert plain_text(canvas.doc.main.blocks[0]) == "hello "
    undo.undo()
    assert plain_text(canvas.doc.main.blocks[0]) == ""


def test_an_ime_commit_goes_through_the_command(quire_window) -> None:
    from PySide6.QtGui import QInputMethodEvent

    canvas, session = _bound(quire_window, "")
    before = session.revision
    event = QInputMethodEvent("", [])
    event.setCommitString("你好")
    canvas.inputMethodEvent(event)
    assert plain_text(canvas.doc.main.blocks[0]) == "你好"
    assert session.revision == before + 1


def test_unbinding_types_directly_again(quire_window, qtbot) -> None:
    canvas, session = _bound(quire_window, "")
    session.bind_view(None)
    assert canvas.controller.text_sink is None
    before = session.revision
    qtbot.keyClicks(canvas, "ab")
    assert plain_text(canvas.doc.main.blocks[0]) == "ab"
    assert session.revision == before


def _time_typing(canvas, qtbot, text: str) -> float:
    para = Paragraph()
    canvas.set_document(make_document(*(f"line {i} of filler text" for i in range(40))))
    canvas.doc.main.blocks.insert(0, para)
    canvas.sync_after_external_edit()
    canvas.controller.pos = DocPos(para.id, 0)
    # Time the typing alone: a collection pause that frees earlier tests' objects on this
    # worker would land on whichever batch it hits and skew the comparison.
    gc.collect()
    gc.disable()
    try:
        start = time.perf_counter()
        qtbot.keyClicks(canvas, text)
        return time.perf_counter() - start
    finally:
        gc.enable()


def test_typing_through_the_command_adds_no_noticeable_latency(quire_window, qtbot) -> None:
    """Best of three batches, through the bus and direct, per keystroke."""
    canvas, session = _bound(quire_window, "")
    text = "the quick brown fox jumps " * 4
    sink = canvas.controller.text_sink
    via_bus, direct = [], []
    for _ in range(3):
        canvas.controller.text_sink = sink
        via_bus.append(_time_typing(canvas, qtbot, text))
        canvas.controller.text_sink = None
        direct.append(_time_typing(canvas, qtbot, text))
    per_key_bus = min(via_bus) / len(text)
    per_key_direct = min(direct) / len(text)
    # The bus adds a lookup, a lock and one change event per key: well under a
    # millisecond. Allow 50% or 2 ms so a loaded CI machine does not flake.
    assert per_key_bus <= max(per_key_direct * 1.5, per_key_direct + 0.002), (
        per_key_bus,
        per_key_direct,
    )
