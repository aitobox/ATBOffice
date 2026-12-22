# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's View > Window group: New Window (#789) and Split (#790)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QSplitter

from atboffice.core.window_manager import WindowManager
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.modules.writer.views.view_modes import ViewMode
from atboffice.ui.shell.quire_ribbon_commands import TABLE_OPTIONS
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.ui.shell.quire_window_ops import new_window

CRAFT = Path(__file__).parents[1] / "docs" / "word" / "craft"


@pytest.fixture
def quire(qtbot):
    WindowManager.reset_instance()
    win = QuireWindow()
    WindowManager.get_instance().register_window(win)
    win.resize(1000, 800)
    win.show()
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(f"Paragraph {i}")]) for i in range(120)]
    win.writer_view.canvas_view.set_document(doc)
    win.set_modified(False)
    yield win
    for w in [win, *WindowManager.get_instance().active_windows]:
        if not w._is_closed:
            w.writer_view.canvas_view.link = None
            w.show_modified(False)
            w.close()
    WindowManager.reset_instance()


def _canvas(win: QuireWindow) -> Any:
    return win.writer_view.canvas_view


def _text(win: QuireWindow, index: int = 0) -> str:
    return plain_text(_canvas(win).doc.main.blocks[index])


def _drain() -> None:
    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_ribbon_offers_new_window_and_split(quire) -> None:
    quire.set_theme("blue", style="ribbon")
    view = next(t for t in quire.ribbon_bar.spec.tabs if t.tab_id == "view")
    group = next(g for g in view.groups if g.label == "窗口")
    cmds = [i if isinstance(i, str) else i.cmd for i in group.items]
    assert {"newWindow", "windowSplit"} <= set(cmds)
    for cmd in ("newWindow", "windowSplit"):
        assert quire.action_registry.has_command(cmd)
        assert quire.action_registry.get_action(cmd).isVisible()


# -- New Window --------------------------------------------------------------------


def test_new_window_shares_document_history_and_title(quire, tmp_path) -> None:
    path = tmp_path / "letter.docx"
    assert quire.save_file(path)
    quire.action_registry.trigger_action("newWindow")
    other = next(w for w in WindowManager.get_instance().active_windows if w is not quire)
    assert _canvas(other).doc is _canvas(quire).doc
    assert quire.windowTitle().startswith("letter.docx:1")
    assert other.windowTitle().startswith("letter.docx:2")

    _canvas(other).controller.insert_text("X")
    assert _text(quire) == "XParagraph 0"
    assert quire.is_modified and other.is_modified
    assert _canvas(quire).pagination is _canvas(other).pagination
    quire.undo()
    assert _text(other) == "Paragraph 0"


def test_saving_in_either_window_saves_the_document_for_both(quire, tmp_path) -> None:
    other = new_window(quire)
    _canvas(quire).controller.insert_text("A")
    assert other.save_file(tmp_path / "both.docx")
    assert not quire.is_modified and not other.is_modified
    assert quire.current_file_path == other.current_file_path
    assert plain_text(read_docx(tmp_path / "both.docx").main.blocks[0]) == "AParagraph 0"


def test_password_reaches_the_new_window(quire) -> None:
    quire._package_password = "secret"
    other = new_window(quire)
    assert other._package_password == "secret"
    other._package_password = None
    other.set_modified(True)
    assert quire._package_password is None


def test_closing_one_window_keeps_history_and_asks_nothing(quire, monkeypatch) -> None:
    asked: list[Any] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: asked.append(a))
    other = new_window(quire)
    _canvas(quire).controller.insert_text("A")
    _canvas(quire).run_undoable(lambda: _canvas(quire).doc.main.blocks.pop() is not None)
    quire.close()
    quire.deleteLater()
    _drain()
    _drain()
    assert not asked
    assert other.is_modified
    assert ":" not in other.windowTitle().split(" — ")[0]
    count = len(_canvas(other).doc.main.blocks)
    other.undo()  # both steps were recorded in the window that is gone
    assert len(_canvas(other).doc.main.blocks) == count + 1
    other.undo()
    assert _text(other) == "Paragraph 0"
    other.redo()
    assert _text(other) == "AParagraph 0"


def test_new_document_in_one_window_leaves_the_other_alone(quire, monkeypatch) -> None:
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: pytest.fail("asked to save"))
    other = new_window(quire)
    _canvas(quire).controller.insert_text("A")
    assert quire.new_file()
    assert other.is_modified and not quire.is_modified
    assert _text(other) == "AParagraph 0"
    _canvas(quire).controller.insert_text("new")
    assert _text(other) == "AParagraph 0"
    other.undo()  # recorded in ``quire``, which shows something else now
    assert _text(other) == "Paragraph 0"
    assert _text(quire) == "new"
    quire.undo()
    assert _text(quire) == ""
    assert not quire.windowTitle().split(" — ")[0].endswith(":1")


def test_a_failed_open_returns_to_the_shared_document(quire) -> None:
    other = new_window(quire)
    shared = _canvas(quire).doc
    _canvas(quire).set_document(Document())
    _canvas(quire).set_document(shared)  # what do_open does when the new file fails
    _canvas(quire).controller.insert_text("Z")
    assert _text(other) == "ZParagraph 0"
    assert _canvas(quire).history is _canvas(other).history


def test_web_layout_in_one_window_does_not_reflow_the_other(quire) -> None:
    doc = _canvas(quire).doc
    doc.main.blocks = [Paragraph(runs=[TextItem("word " * 200)])]
    _canvas(quire).refresh_layout()
    other = new_window(quire)
    other.resize(500, 600)
    _drain()
    width = _canvas(quire).pagination.pages[0].width
    other.switch_view_mode(ViewMode.WEB)
    assert _canvas(quire).pagination.pages[0].width == width
    assert _canvas(other).pagination.pages[0].width != width
    _canvas(quire).controller.insert_text("Q")
    assert _canvas(quire).pagination.pages[0].width == width
    assert _canvas(other).pagination.pages[0].width != width


# -- Split -------------------------------------------------------------------------


def _split(quire: QuireWindow) -> Any:
    quire.action_registry.trigger_action("windowSplit")
    _drain()
    pane = quire.writer_view.split_canvas
    assert pane is not None
    return pane


def test_split_panes_scroll_apart_and_edit_one_document(quire, tmp_path) -> None:
    main = _canvas(quire)
    pane = _split(quire)
    assert quire.action_registry.get_action("windowSplit").isChecked()
    pane.verticalScrollBar().setValue(pane.verticalScrollBar().maximum())
    assert main.verticalScrollBar().value() == 0

    last = main.doc.main.blocks[-1]
    pane.controller.set_pos(DocPos(last.id, 0))
    assert main.controller.pos == DocPos(last.id, 0)  # commands act where the pane is
    pane.setFocus()
    QTest.keyClicks(pane, "hi ")
    assert main.verticalScrollBar().value() == 0
    assert plain_text(last) == "hi Paragraph 119"
    assert quire.is_modified
    assert quire.save_file(tmp_path / "split.docx")
    assert plain_text(read_docx(tmp_path / "split.docx").main.blocks[-1]) == "hi Paragraph 119"
    quire.undo()
    assert _text(quire, -1) == "Paragraph 119"


def test_formatting_picked_on_the_ribbon_applies_to_text_typed_in_the_pane(quire) -> None:
    main = _canvas(quire)
    pane = _split(quire)
    first = main.doc.main.blocks[0]
    pane.controller.set_pos(DocPos(first.id, 0))
    quire.action_registry.trigger_action("bold")
    pane.setFocus()
    QTest.keyClicks(pane, "B")
    run = main.doc.main.blocks[0].runs[0]
    assert run.text == "B" and run.r_pr.b
    main.show_formatting_marks = True
    main.viewport().update()
    _drain()
    pane.grab()
    main.grab()
    assert pane.show_formatting_marks


def test_removing_the_split_keeps_the_document_and_the_history(quire) -> None:
    main = _canvas(quire)
    pane = _split(quire)
    pane.controller.insert_text("P")
    quire.action_registry.trigger_action("windowSplit")
    assert quire.writer_view.split_canvas is None
    assert not quire.action_registry.get_action("windowSplit").isChecked()
    _drain()
    _drain()
    assert not quire.findChildren(QSplitter, "windowSplitter")
    assert main.isVisible() and _text(quire) == "PParagraph 0"
    quire.undo()  # recorded in the pane that is gone
    assert _text(quire) == "Paragraph 0"


def test_dragging_the_divider_to_the_edge_removes_the_split(quire) -> None:
    pane = _split(quire)
    pane.verticalScrollBar().setValue(900)
    splitter = quire.writer_view._splitter
    splitter.moveSplitter(0, 1)
    for _ in range(3):
        _drain()
    assert quire.writer_view.split_canvas is None
    assert _canvas(quire).verticalScrollBar().value() == 900


def test_opening_another_document_removes_the_split(quire) -> None:
    _split(quire)
    assert quire.new_file()
    assert quire.writer_view.split_canvas is None
    _canvas(quire).controller.insert_text("n")
    assert _text(quire) == "n"
    assert quire._bound_undo_service is _canvas(quire).history
    assert all(link.doc is None for link in _canvas(quire).left_links)


def test_header_editing_started_in_the_pane_is_the_windows(quire) -> None:
    pane = _split(quire)
    pane.enter_header_footer_mode("hdr", 0)
    main = _canvas(quire)
    assert main.hf_edit_kind == "hdr"
    assert main.controller.hf_story() is not None
    pane.setFocus()
    QTest.keyClick(pane, Qt.Key.Key_H)
    assert any(plain_text(b).lower() == "h" for s in main.doc.hf.values() for b in s.blocks)
    quire.toolbar_commands.close_header_footer()
    pane.grab()
    assert pane.hf_edit_kind is None and pane.controller.hf_story() is None


def test_split_and_new_window_together(quire) -> None:
    pane = _split(quire)
    other = new_window(quire)
    assert other.windowTitle().split(" — ")[0].endswith(":2")
    _canvas(other).controller.insert_text("W")
    assert _text(quire) == "WParagraph 0"
    assert pane.pagination is _canvas(other).pagination
    quire.close()
    _drain()
    _canvas(other).controller.insert_text("V")
    other.undo()
    assert _text(other).endswith("Paragraph 0")


# -- Table Style Options and shortcuts ---------------------------------------------


def test_table_style_options_follow_and_change_the_table(quire, tmp_path) -> None:
    source = CRAFT / "openxml-sdk__0d69f135d93c__Table with style.docx"
    assert quire.open_file(source)
    canvas, reg = _canvas(quire), quire.action_registry
    table = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    canvas.controller.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    quire._sync_toolbar_states()
    on = {a for a, _label, _param in TABLE_OPTIONS if reg.get_action(a).isChecked()}
    assert on == {"tableHeaderRow", "tableFirstColumn", "tableBandedRows"}

    reg.trigger_action("tableHeaderRow")
    reg.trigger_action("tableLastColumn")
    assert not reg.get_action("tableHeaderRow").isChecked()
    assert reg.get_action("tableLastColumn").isChecked()
    assert quire.save_file(tmp_path / "look.docx")
    saved = next(
        b for b in read_docx(tmp_path / "look.docx").main.blocks if isinstance(b, Table)
    ).tbl_pr
    assert saved.look["lastCol"] and not saved.look["firstRow"]
    assert saved.look_src["val"] == "0580"
    quire.undo()
    quire.undo()
    quire._sync_toolbar_states()
    assert reg.get_action("tableHeaderRow").isChecked()


def test_table_design_tab_shows_the_style_options(quire) -> None:
    quire.set_theme("blue", style="ribbon")
    table = next(c for c in quire.ribbon_bar.spec.contextual if c.set_id == "table")
    design = next(t for t in table.tabs if t.tab_id == "tableDesign")
    options = next(g for g in design.groups if g.label == "表格样式选项")
    assert set(options.items) == {aid for aid, _label, _param in TABLE_OPTIONS}


def test_alt_ctrl_m_inserts_a_comment(quire, monkeypatch) -> None:
    called: list[bool] = []
    monkeypatch.setattr(quire.writer_view, "_ask_comment_text", lambda *a: called.append(True))
    action = quire.action_registry.get_action("insertComment")
    assert action in quire.actions()  # works while no toolbar shows it
    keys = QKeySequence("Alt+Ctrl+M").toString()
    owners = [
        aid
        for aid, act in quire.action_registry._actions.items()
        if keys in [seq.toString() for seq in act.shortcuts()]
    ]
    assert owners == ["insertComment"]
    action.trigger()
    assert called


def test_ui_audit_matches_shortcuts_in_any_modifier_order() -> None:
    from scripts.office_diff.diff_msoffice_ui import _norm_shortcut

    assert _norm_shortcut("Alt+Ctrl+M") == _norm_shortcut("Ctrl+Alt+M") == "ctrl+alt+m"
    assert _norm_shortcut("Ctrl+Shift+:") == "ctrl+shift+:"
    assert _norm_shortcut("Ctrl++") == "ctrl++"
    assert _norm_shortcut("F7") == "f7"
