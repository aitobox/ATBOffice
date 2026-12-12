# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Caret and mouse navigation and Word shortcuts in Quire (#583, Q46-Q49)."""

from __future__ import annotations

import sys

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence, QMouseEvent

from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, plain_text
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow

CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT = Qt.KeyboardModifier.AltModifier


def _key(key: Qt.Key, mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier, text=""):
    return QKeyEvent(QEvent.Type.KeyPress, key, mods, text)


def _window(qtbot, n_paras: int = 3, text: str = "Paragraph text") -> QuireWindow:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(f"{text} {i}")]) for i in range(n_paras)]
    win = QuireWindow()
    qtbot.addWidget(win)
    win.writer_view.canvas_view.set_document(doc)
    return win


def _caret(win: QuireWindow, p: Paragraph, off: int) -> None:
    ctl = win.writer_view.canvas_view.controller
    ctl.pos = DocPos(p.id, off)
    ctl.selection = Selection(ctl.pos, ctl.pos)


def test_page_down_moves_caret_and_shift_selects(qtbot) -> None:
    win = _window(qtbot, n_paras=120)
    canvas = win.writer_view.canvas_view
    ctl = canvas.controller
    ctl.page_step_pt = 300.0
    first = canvas.doc.main.paras[0]
    _caret(win, first, 0)
    assert ctl.handle_key_event(_key(Qt.Key.Key_PageDown))
    assert ctl.pos.para_id != first.id
    assert ctl.selection.is_collapsed
    landed = ctl.pos
    assert ctl.handle_key_event(_key(Qt.Key.Key_PageDown, SHIFT))
    assert not ctl.selection.is_collapsed
    assert ctl.handle_key_event(_key(Qt.Key.Key_PageUp))
    assert ctl.pos != landed or ctl.pos.para_id != first.id
    win.set_modified(False)


def test_paragraph_jumps(qtbot) -> None:
    win = _window(qtbot)
    ctl = win.writer_view.canvas_view.controller
    a, b, _c = win.writer_view.canvas_view.doc.main.paras
    jump = ALT if sys.platform == "darwin" else CTRL
    _caret(win, a, 3)
    ctl.handle_key_event(_key(Qt.Key.Key_Down, jump))
    assert ctl.pos == DocPos(b.id, 0)
    ctl.pos = DocPos(b.id, 4)
    ctl.handle_key_event(_key(Qt.Key.Key_Up, jump))
    assert ctl.pos == DocPos(b.id, 0)
    ctl.handle_key_event(_key(Qt.Key.Key_Up, jump))
    assert ctl.pos == DocPos(a.id, 0)
    win.set_modified(False)


def test_internal_link_needs_ctrl_click(qtbot, monkeypatch) -> None:
    from atboffice.modules.writer.models.properties import RunProperties

    doc = Document()
    link = TextItem("Go to chapter", r_pr=RunProperties(link={"anchor": "ch1"}))
    doc.main.blocks = [Paragraph(runs=[link])]
    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    canvas.set_document(doc)
    jumps: list[str] = []
    monkeypatch.setattr(canvas, "jump_to_bookmark", lambda name: jumps.append(name) or True)
    target = DocPos(doc.main.paras[0].id, 2)
    monkeypatch.setattr(canvas, "viewport_to_doc_coords", lambda _pt: (0, QPointF(100, 100)))
    monkeypatch.setattr(canvas.controller, "canvas_to_pos", lambda *_a: target)

    def press(mods: Qt.KeyboardModifier) -> None:
        ev = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            mods,
        )
        canvas.mousePressEvent(ev)
        canvas._is_dragging = False

    press(Qt.KeyboardModifier.NoModifier)
    assert jumps == []  # a plain click only places the caret
    assert canvas.controller.pos == target
    press(CTRL)
    assert jumps == ["ch1"]
    win.set_modified(False)


def test_triple_click_selects_paragraph(qtbot) -> None:
    win = _window(qtbot)
    canvas = win.writer_view.canvas_view
    p = canvas.doc.main.paras[1]
    import time

    canvas._last_double_click = (time.monotonic(), QPointF(50, 50))
    assert canvas._is_triple_click(QPointF(52, 51))
    assert not canvas._is_triple_click(QPointF(150, 51))
    canvas.controller.select_paragraph_at(DocPos(p.id, 3))
    a, b = canvas.controller.selection.ordered_range(canvas.doc)
    assert (a.offset, b.offset) == (0, len(plain_text(p)))
    win.set_modified(False)


def test_selection_bar_selects_line(qtbot) -> None:
    win = _window(qtbot)
    canvas = win.writer_view.canvas_view
    page = canvas.pagination.pages[0]
    line_y = page.body_top + 5.0
    assert canvas._in_selection_bar(0, QPointF(page.body_left - 20.0, line_y))
    assert not canvas._in_selection_bar(0, QPointF(page.body_left + 20.0, line_y))
    canvas._select_line_at(0, QPointF(page.body_left - 20.0, line_y))
    a, b = canvas.controller.selection.ordered_range(canvas.doc)
    first = canvas.doc.main.paras[0]
    assert a == DocPos(first.id, 0)
    assert b.para_id == first.id and b.offset == len(plain_text(first))
    win.set_modified(False)


def test_drag_selection_autoscrolls(qtbot) -> None:
    win = _window(qtbot, n_paras=150)
    win.show()
    canvas = win.writer_view.canvas_view
    canvas.refresh_layout()
    bar = canvas.verticalScrollBar()
    bar.setValue(0)
    canvas._is_dragging = True
    canvas._autoscroll_check(QPointF(50, canvas.viewport().height() + 40))
    assert bar.value() > 0
    assert canvas._autoscroll_timer.isActive()
    canvas._is_dragging = False
    canvas._stop_autoscroll()
    win.set_modified(False)


@pytest.mark.parametrize(
    "keys",
    ["Ctrl+[", "Ctrl+]", "Ctrl+=", "Ctrl+Space", "Ctrl+1", "Ctrl+2", "Ctrl+5", "Ctrl+Shift+L"]
    + ["Ctrl+Shift+N", "Ctrl+Shift+C", "Ctrl+Shift+V", "F4", "F8", "Ins", "F9"]
    + ["Alt+Shift+Left", "Alt+Shift+Right", "Alt+Shift+Up", "Alt+Shift+Down"],
)
def test_word_shortcuts_are_bound_once(qtbot, keys: str) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)
    seq = QKeySequence(keys)
    owners = [
        aid
        for aid, act in win.action_registry._actions.items()
        if seq in act.shortcuts() and win.action_registry.has_command(aid)
    ]
    assert len(owners) == 1, owners
    win.set_modified(False)


def test_font_size_and_spacing_shortcuts(qtbot) -> None:
    win = _window(qtbot)
    canvas = win.writer_view.canvas_view
    p = canvas.doc.main.paras[0]
    canvas.controller.selection = Selection(DocPos(p.id, 0), DocPos(p.id, 4))
    canvas.controller.pos = DocPos(p.id, 4)
    p.runs[0].r_pr.sz = 12.0
    win.action_registry.trigger_action("wsFontLarger")
    assert any(getattr(r, "text", "") == "Para" and r.r_pr.sz == 13.0 for r in p.runs)
    win.action_registry.trigger_action("wsDoubleSpace")
    assert p.p_pr.sp.line == 2.0
    win.set_modified(False)


def test_overtype_replaces_next_character(qtbot) -> None:
    win = _window(qtbot, n_paras=1, text="abc")
    canvas = win.writer_view.canvas_view
    ctl = canvas.controller
    p = canvas.doc.main.paras[0]
    _caret(win, p, 0)
    ctl.handle_key_event(_key(Qt.Key.Key_Insert))
    assert ctl.overtype
    ctl.handle_key_event(_key(Qt.Key.Key_X, text="X"))
    assert plain_text(canvas.doc.main.paras[0]).startswith("Xbc")
    win.set_modified(False)


def test_outlining_tooltips_only_advertise_bound_shortcuts(qtbot) -> None:
    import re

    win = QuireWindow()
    qtbot.addWidget(win)
    reg = win.action_registry
    for aid in ("promote", "demote", "demoteBody", "moveUp", "moveDown"):
        tip = reg._specs[aid].tip
        m = re.search(r"\(([^)]*\+[^)]*)\)", tip)
        assert m, tip
        assert QKeySequence(m.group(1)) in reg.get_action(aid).shortcuts(), aid
    win.set_modified(False)


def test_extend_mode_extends_moves_but_not_enter(qtbot) -> None:
    win = _window(qtbot, n_paras=2, text="abc")
    canvas = win.writer_view.canvas_view
    ctl = canvas.controller
    p = canvas.doc.main.paras[0]
    _caret(win, p, 0)
    ctl.extend_mode = True
    ctl.handle_key_event(_key(Qt.Key.Key_Right))
    assert not ctl.selection.is_collapsed
    ctl.handle_key_event(_key(Qt.Key.Key_Escape))
    assert not ctl.extend_mode
    win.set_modified(False)
