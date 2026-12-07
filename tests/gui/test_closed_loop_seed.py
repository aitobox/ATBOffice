# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Seed cases for the five-step closed-loop GUI harness (issue #499)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from atboffice.modules.spreadsheet.views.editor_controller import EditorMode
from atboffice.modules.writer.models.document import Paragraph, plain_text
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from tests.gui.closed_loop import ClosedLoop


@pytest.fixture
def make_loop(qtbot, tmp_path):
    loops: list[ClosedLoop] = []

    def factory(window_cls: type) -> ClosedLoop:
        loop = ClosedLoop(window_cls, tmp_path, qtbot)
        loops.append(loop)
        return loop

    yield factory
    for loop in loops:
        loop.close()


# -- Quire ---------------------------------------------------------------------


def _quire_text(win: Any) -> str:
    doc = win.writer_view.canvas_view.doc
    return "\n".join(plain_text(b) for b in doc.main.blocks if isinstance(b, Paragraph))


def test_closed_loop_quire_type_text(make_loop) -> None:
    loop = make_loop(QuireWindow)

    def type_text(win: Any) -> None:
        win.writer_view.canvas_view.controller.insert_text("Closed loop")

    def has_text(win: Any) -> None:
        assert "Closed loop" in _quire_text(win)

    def no_text(win: Any) -> None:
        assert "Closed loop" not in _quire_text(win)

    loop.edit(type_text, has_text)
    loop.undo_redo(no_text, has_text)
    loop.save_and_reopen(has_text)


def test_closed_loop_quire_insert_shape(make_loop) -> None:
    loop = make_loop(QuireWindow)

    def count_shapes(win: Any) -> int:
        doc = win.writer_view.canvas_view.doc
        return sum(
            1
            for b in doc.main.blocks
            if isinstance(b, Paragraph)
            for r in b.runs
            if type(r).__name__ in {"ShapeItem", "PictureItem", "DrawingItem"}
        )

    base = count_shapes(loop.win)
    loop.edit(lambda w: w.insert_shape("rect"), lambda w: _assert(count_shapes(w) == base + 1))
    loop.undo_redo(
        lambda w: _assert(count_shapes(w) == base),
        lambda w: _assert(count_shapes(w) == base + 1),
    )
    loop.save_and_reopen(lambda w: _assert(count_shapes(w) >= 1))


# -- Ledger --------------------------------------------------------------------


def _ledger_set(win: Any, r: int, c: int, text: str) -> None:
    ctrl = win.spreadsheet_view.editor_controller
    ctrl.begin_edit(r, c, mode=EditorMode.EDIT)
    ctrl.in_cell_editor.setText(text)
    ctrl.commit()


def test_closed_loop_ledger_cell_edit(make_loop) -> None:
    loop = make_loop(LedgerWindow)

    def value(win: Any, r: int, c: int) -> Any:
        return win.spreadsheet_view.model.get_cell_value(r, c)

    loop.edit(lambda w: _ledger_set(w, 0, 0, "Loop"), lambda w: _assert(value(w, 0, 0) == "Loop"))
    loop.edit(lambda w: _ledger_set(w, 1, 0, "42"), lambda w: _assert(value(w, 1, 0) == 42))
    loop.undo_redo(
        lambda w: _assert(value(w, 1, 0) in (None, "")),
        lambda w: _assert(value(w, 1, 0) == 42),
    )
    loop.save_and_reopen(lambda w: _assert(value(w, 0, 0) == "Loop" and value(w, 1, 0) == 42))


def test_closed_loop_ledger_insert_shape(make_loop) -> None:
    loop = make_loop(LedgerWindow)

    def count(win: Any) -> int:
        return len(win.spreadsheet_view.model.drawings)

    loop.edit(lambda w: w.insert_shape("rect"), lambda w: _assert(count(w) == 1))
    loop.undo_redo(lambda w: _assert(count(w) == 0), lambda w: _assert(count(w) == 1))
    loop.save_and_reopen(lambda w: _assert(count(w) == 1))


# -- Lectern -------------------------------------------------------------------


def _lectern_draw_rect(win: Any) -> None:
    canvas = win.presentation_view.workspace.canvas_view
    win.set_drawing_tool({"kind": "shape", "geom": "rect"})
    vp = canvas.viewport()
    QTest.mousePress(
        vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(180, 160)
    )
    QTest.mouseMove(vp, QPoint(320, 260))
    QTest.mouseRelease(
        vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(320, 260)
    )


def test_closed_loop_lectern_insert_shape(make_loop) -> None:
    loop = make_loop(LecternWindow)
    base = len(loop.win.presentation.slides[0].shapes)

    def count(win: Any) -> int:
        return len(win.presentation.slides[0].shapes)

    loop.edit(_lectern_draw_rect, lambda w: _assert(count(w) == base + 1))
    loop.undo_redo(lambda w: _assert(count(w) == base), lambda w: _assert(count(w) == base + 1))
    loop.save_and_reopen(lambda w: _assert(count(w) == base + 1))


def _assert(cond: bool) -> None:
    assert cond
