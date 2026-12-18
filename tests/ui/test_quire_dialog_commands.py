# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's dialogs return parameters and the window sends them through the bus (#702)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import atboffice.modules.writer.dialogs as writer_dialogs
from atboffice.modules.writer.models.document import BookmarkStartItem, TextItem, plain_text
from atboffice.ui.shell.quire_window import QuireWindow
from tests.writer.quire_command_helpers import make_document

#: Model helpers that edit a document in place; dialogs hand edits to the window instead.
_MUTATORS = {
    "insert_text_in_paragraph",
    "delete_range_in_paragraph",
    "split_paragraph",
    "track_delete_in_paragraph",
    "delete_span",
}


def test_dialogs_call_no_in_place_text_edits() -> None:
    for path in Path(writer_dialogs.__file__).parent.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                assert name not in _MUTATORS, f"{path.name}:{node.lineno} calls {name}"


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1000, 700)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _commands(win: QuireWindow, *lines: str) -> list[str]:
    win.writer_view.canvas_view.set_document(make_document(*lines))
    names: list[str] = []
    win.ensure_session().add_observer(lambda c: names.append(c.detail.get("command", "")))
    return names


def test_hyperlink_dialog_result_goes_through_the_bus(quire: QuireWindow) -> None:
    names = _commands(quire, "")
    quire._insert_hyperlink(
        {"text": "site", "target": "https://example.com", "kind": "external", "screentip": "tip"}
    )
    assert names == ["quire.insert.hyperlink"]
    runs = quire.writer_view.canvas_view.doc.main.blocks[0].runs
    link = next(r for r in runs if isinstance(r, TextItem) and r.r_pr.link)
    assert link.text == "site" and link.r_pr.link["url"] == "https://example.com"
    assert quire.is_modified
    quire.undo_service().undo()
    assert plain_text(quire.writer_view.canvas_view.doc.main.blocks[0]) == ""
    quire._insert_hyperlink({"text": "", "target": "  "})
    assert names == ["quire.insert.hyperlink"]


class _Bookmarks:
    def __init__(self, names: list[str]) -> None:
        self._names = names

    def get_bookmarks(self) -> list[str]:
        return self._names

    def get_selected_bookmark(self) -> str:
        return ""


def _bookmarks(win: QuireWindow) -> list[str]:
    paragraph = win.writer_view.canvas_view.doc.main.blocks[0]
    return [r.name for r in paragraph.runs if isinstance(r, BookmarkStartItem)]


def test_bookmark_dialog_syncs_through_the_bus_as_one_step(quire: QuireWindow) -> None:
    names = _commands(quire, "Hello")
    quire._apply_bookmarks(_Bookmarks(["one", "two"]))
    assert names == ["quire.insert.bookmark", "quire.insert.bookmark"]
    assert sorted(_bookmarks(quire)) == ["one", "two"]
    quire._apply_bookmarks(_Bookmarks(["two"]))
    assert names[-1] == "quire.insert.delete_bookmark"
    assert _bookmarks(quire) == ["two"]
    quire.undo_service().undo()
    assert sorted(_bookmarks(quire)) == ["one", "two"]
    quire.undo_service().undo()
    assert _bookmarks(quire) == []
