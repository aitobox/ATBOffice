# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Find & Replace is undoable, dirty-aware and correct in every editor (issue #506)."""

from __future__ import annotations

from typing import Any

import pytest

from atboffice.core.search import SearchMatch, SearchOptions, WriterSearchAdapter
from atboffice.modules.writer.models.document import Paragraph, plain_text
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow


def test_options_literal_and_regex_replacement() -> None:
    lit = SearchOptions(text="a.b", replace_text=r"x\1\\y")
    assert lit.replace_in("a.b and a.b") == (r"x\1\\y and x\1\\y", 2)
    rx = SearchOptions(text=r"(\w+)@(\w+)", replace_text=r"\2 at \1", use_regex=True)
    assert rx.replace_in("me@home") == ("home at me", 1)
    # Only the match at the given offset is replaced.
    assert SearchOptions(text="ab", replace_text="X").replace_in("ab ab", start=3) == ("ab X", 1)


def test_search_options_has_no_unimplemented_scope() -> None:
    assert not hasattr(SearchOptions(), "scope")


@pytest.fixture
def ledger(qtbot) -> Any:
    win = LedgerWindow()
    qtbot.addWidget(win)
    yield win
    win.set_modified(False)


def test_ledger_replace_all_is_one_undo_step_dirty_and_recalculates(ledger) -> None:
    model = ledger.spreadsheet_view.model
    model.set_cell_value(0, 0, "a.b")
    model.set_cell_value(1, 0, "xa.bx")
    ledger.set_modified(False)
    svc = ledger.undo_service()
    before = svc.stack.index() if svc is not None else None
    n = ledger.search_adapter.replace_all(SearchOptions(text="a.b", replace_text=r"\1"))
    assert n == 2
    assert model.get_cell_value(0, 0) == r"\1" and model.get_cell_value(1, 0) == r"x\1x"
    assert ledger.is_modified
    if svc is not None:
        assert svc.stack.index() == before + 1
    ledger.undo()
    assert model.get_cell_value(0, 0) == "a.b" and model.get_cell_value(1, 0) == "xa.bx"


def test_ledger_replace_one_targets_the_match_offset(ledger) -> None:
    model = ledger.spreadsheet_view.model
    model.set_cell_value(0, 0, "cat cat")
    opts = SearchOptions(text="cat", replace_text="dog")
    ledger.search_adapter.replace_one(opts, SearchMatch((0, 0), 4, 7, "cat"))
    assert model.get_cell_value(0, 0) == "cat dog"


def test_ledger_search_follows_the_active_sheet(ledger) -> None:
    wb = ledger.spreadsheet_view.workbook
    ledger.spreadsheet_view.model.set_cell_value(0, 0, "first")
    second = wb.add_sheet(name="Two")
    second.set_cell_value(0, 0, "needle")
    ledger.spreadsheet_view.sheet_tab_bar.set_active_index(1)
    matches = ledger.search_adapter.find_all(SearchOptions(text="needle"))
    assert [m.target_id for m in matches] == [(0, 0)]


def _quire_text(win: Any) -> str:
    doc = win.writer_view.canvas_view.doc
    return "\n".join(plain_text(b) for b in doc.main.blocks if isinstance(b, Paragraph))


def test_quire_regex_backreference_and_upward_replace(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    canvas.controller.insert_text("ab1 ab2 ab3")
    adapter = WriterSearchAdapter(canvas.doc, canvas.controller, win.writer_view)
    opts = SearchOptions(text=r"ab(\d)", replace_text=r"<\1>", use_regex=True, direction="up")
    last = adapter.find_next(opts)
    assert last is not None and last.start == 8
    nxt = adapter.replace_one(opts, last)
    assert "ab1 ab2 <3>" in _quire_text(win)
    assert nxt is not None and nxt.start == 4  # continues upward, not wrapping
    win.undo()
    assert "ab1 ab2 ab3" in _quire_text(win)
    win.set_modified(False)


def test_lectern_replace_all_is_undoable_and_dirty(qtbot, qapp) -> None:
    from atboffice.modules.presentation.tools.text_search import PresentationSearchAdapter

    win = LecternWindow()
    qtbot.addWidget(win)
    pres = win.presentation
    shape = next(sh for s in pres.slides for sh in s.shapes if sh.text is not None)
    from atboffice.modules.presentation.models.text import Paragraph as PPara
    from atboffice.modules.presentation.models.text import TextRun

    shape.text.paragraphs = [PPara(runs=[TextRun(text="hello world")])]
    win.history.reset()
    win.set_modified(False)
    adapter = PresentationSearchAdapter(
        pres, on_focus=lambda *a: None, on_changed=win.lectern_commands.after_text_replace
    )
    assert adapter.replace_all(SearchOptions(text="world", replace_text="deck")) == 1
    qapp.processEvents()
    win.flush_pending_edits()
    assert win.is_modified
    assert shape.text.paragraphs[0].runs[0].text == "hello deck"
    win.undo()
    shape_after = next(sh for s in win.presentation.slides for sh in s.shapes if sh.id == shape.id)
    assert shape_after.text.paragraphs[0].runs[0].text == "hello world"
    win.set_modified(False)
