# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Regression tests for Quire native Qt IME and P0 interaction fixes."""

from __future__ import annotations

from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QFocusEvent, QGuiApplication, QInputMethodEvent, QKeyEvent, QMouseEvent
from PySide6.QtWidgets import QApplication

from atboffice.core.search import SearchOptions
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    plen,
    ptext,
    reindex,
)
from atboffice.modules.writer.models.properties import NumberingRef, ParagraphProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow


def test_quire_ime_enabled_queries_preedit_commit_and_focus(qtbot) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("你好")])]
    reindex(doc)
    canvas = WriterCanvasView(doc=doc)
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()
    canvas.setFocus()
    QApplication.processEvents()

    assert canvas.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
    assert canvas.inputMethodQuery(Qt.InputMethodQuery.ImEnabled) is True
    assert canvas.inputMethodQuery(Qt.InputMethodQuery.ImSurroundingText) == "你好"
    assert canvas.inputMethodQuery(Qt.InputMethodQuery.ImCursorPosition) == 0

    rect_before = canvas.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
    assert rect_before is not None and rect_before.height() >= 12

    # 1. Preedit composition must NOT mutate doc or undo history
    canvas.controller.set_caret(doc.main.paras[0].id, 2)
    preedit_ev = QInputMethodEvent("zhong'wen", [])
    canvas.inputMethodEvent(preedit_ev)
    assert canvas._ime_preedit == "zhong'wen"
    assert ptext(doc.main.paras[0]) == "你好"
    assert not canvas.can_undo()

    # Preedit cursor advances ImCursorRectangle
    rect_composing = canvas.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
    assert rect_composing.x() >= rect_before.x()

    # Paint smoke with active preedit
    canvas.viewport().repaint()
    QApplication.processEvents()

    # 2. Commit Chinese text -> writes doc, clears preedit, and is undoable
    commit_ev = QInputMethodEvent()
    commit_ev.setCommitString("中文")
    canvas.inputMethodEvent(commit_ev)
    assert canvas._ime_preedit == ""
    assert ptext(doc.main.paras[0]) == "你好中文"
    assert canvas.controller.pos.offset == 4
    assert canvas.can_undo()

    assert canvas.undo()
    assert ptext(doc.main.paras[0]) == "你好"

    # 3. Focus out stops idle caret blink timer and clears stray preedit
    canvas.inputMethodEvent(QInputMethodEvent("ce'shi", []))
    assert canvas._ime_preedit == "ce'shi"
    canvas.focusOutEvent(QFocusEvent(QFocusEvent.Type.FocusOut, Qt.FocusReason.MouseFocusReason))
    assert not canvas.controller._blink_timer.isActive()
    assert canvas._ime_preedit == ""


def test_quire_ime_replacement_and_mouse_commit(qtbot) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("abc")])]
    reindex(doc)
    canvas = WriterCanvasView(doc=doc)
    qtbot.addWidget(canvas)
    canvas.resize(600, 400)
    canvas.show()
    canvas.controller.set_caret(doc.main.paras[0].id, 3)

    ev = QInputMethodEvent()
    ev.setCommitString("测试", -1, 1)
    canvas.inputMethodEvent(ev)
    assert ptext(doc.main.paras[0]) == "ab测试"

    # Mouse press during composition clears/commits without crashing
    canvas.inputMethodEvent(QInputMethodEvent("pin", []))
    press = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(120.0, 120.0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    canvas.mousePressEvent(press)
    assert canvas._ime_preedit == ""


def test_quire_cut_copy_paste_routing_multiline_and_html(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    canvas = win.writer_view.canvas_view
    canvas.controller.insert_text("Hello World")
    p = canvas.doc.main.paras[0]
    canvas.controller.selection = Selection(DocPos(p.id, 0), DocPos(p.id, 5))
    canvas.controller.pos = DocPos(p.id, 5)

    # BaseOfficeWindow copy/cut/paste routes cleanly to WriterView -> WriterCanvasView
    win.copy()
    cb = QGuiApplication.clipboard()
    assert cb.text() == "Hello"

    win.cut()
    assert ptext(p) == " World"

    # Multiline plain text splits into multiple paragraphs
    mime = QMimeData()
    mime.setText("Line1\nLine2")
    cb.setMimeData(mime)
    win.paste()
    assert len(canvas.doc.main.paras) == 2
    assert ptext(canvas.doc.main.paras[0]) == "Line1"
    assert ptext(canvas.doc.main.paras[1]) == "Line2 World"

    # Rich HTML paste preserves bold run formatting
    mime_html = QMimeData()
    mime_html.setHtml("<html><body><b>BoldPart</b>Plain</body></html>")
    mime_html.setText("BoldPartPlain")
    cb.setMimeData(mime_html)
    canvas.controller.set_caret(canvas.doc.main.paras[0].id, 0)
    win.paste()
    first_para = canvas.doc.main.paras[0]
    assert ptext(first_para).startswith("BoldPartPlain")
    assert any(getattr(r, "text", "") == "BoldPart" and r.r_pr.b for r in first_para.runs)


def test_quire_tab_breaks_ctrl_guard_and_cjk_word_select(qtbot) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Hello 中文测试 world")])]
    reindex(doc)
    canvas = WriterCanvasView(doc=doc)
    qtbot.addWidget(canvas)
    p = doc.main.paras[0]

    # Ctrl+X/unbound Ctrl combo must NOT insert printable char
    canvas.controller.set_caret(p.id, 0)
    ev_ctrl = QKeyEvent(
        QKeyEvent.Type.KeyPress,
        Qt.Key.Key_X,
        Qt.KeyboardModifier.ControlModifier,
        "x",
    )
    canvas.controller.handle_key_event(ev_ctrl)
    assert ptext(p).startswith("Hello")

    # CJK select_word_at selects 1 CJK char, not whole Chinese span
    canvas.controller.select_word_at(DocPos(p.id, 6))
    assert canvas.controller.get_selected_text() == "中"

    # Tab inserts TabItem in body paragraph
    canvas.controller.set_caret(p.id, 0)
    ev_tab = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier)
    assert canvas.controller.handle_key_event(ev_tab)
    assert p.runs[0].t == "tab"

    # Shift+Enter inserts line break; Ctrl+Enter inserts page break
    ev_line = QKeyEvent(
        QKeyEvent.Type.KeyPress,
        Qt.Key.Key_Return,
        Qt.KeyboardModifier.ShiftModifier,
    )
    assert canvas.controller.handle_key_event(ev_line)
    assert any(r.t == "br" and r.break_type == "line" for r in p.runs)

    ev_page = QKeyEvent(
        QKeyEvent.Type.KeyPress,
        Qt.Key.Key_Return,
        Qt.KeyboardModifier.ControlModifier,
    )
    assert canvas.controller.handle_key_event(ev_page)
    assert any(r.t == "br" and r.break_type == "page" for r in p.runs)

    # List item Tab indents level
    p.p_pr = ParagraphProperties(num=NumberingRef(id="1", lvl=0))
    canvas.controller.set_caret(p.id, 0)
    assert canvas.controller.handle_key_event(ev_tab)
    assert p.p_pr.num.lvl == 1


def test_quire_table_editing_hit_test_tab_and_selection_paint(qtbot) -> None:
    doc = Document()
    canvas = WriterCanvasView(doc=doc)
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()
    canvas.insert_table(rows=2, cols=2)

    tbl = next(b for b in canvas.doc.main.blocks if isinstance(b, Table))
    p00 = tbl.rows[0].cells[0].blocks[0]
    canvas.controller.set_caret(p00.id, 0)
    canvas.controller.insert_text("CellOne")

    # Enter inside table cell splits paragraph INSIDE cell.blocks, not doc.main.blocks
    main_count_before = len(canvas.doc.main.blocks)
    canvas.controller.insert_paragraph_break()
    assert len(canvas.doc.main.blocks) == main_count_before
    assert len(tbl.rows[0].cells[0].blocks) == 2

    # Backspace at start of 2nd paragraph in cell merges inside cell.blocks
    canvas.controller.delete_backspace()
    assert len(tbl.rows[0].cells[0].blocks) == 1
    assert ptext(tbl.rows[0].cells[0].blocks[0]) == "CellOne"

    # Click inside middle of cell text resolves non-zero character offset
    page_idx, pt_end, _ = canvas.controller.pos_to_canvas(DocPos(p00.id, 7))
    hit_pos = canvas.controller.canvas_to_pos(page_idx, QPointF(pt_end.x() - 2.0, pt_end.y() + 4.0))
    assert hit_pos.para_id == p00.id
    assert hit_pos.offset > 0

    # Paint selection inside table cell without errors
    canvas.controller.selection = Selection(DocPos(p00.id, 1), DocPos(p00.id, 5))
    canvas.viewport().repaint()
    QApplication.processEvents()

    # Tab advances through cells and appends row at last cell
    for _ in range(4):
        assert canvas.controller.handle_tab(backward=False)
    assert len(tbl.rows) == 3


def test_quire_collapsed_caret_pending_format_and_word_format(qtbot) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("hello")])]
    reindex(doc)
    canvas = WriterCanvasView(doc=doc)
    qtbot.addWidget(canvas)
    p = doc.main.paras[0]

    # Collapsed caret at end -> toggling Bold sets pending_r_pr, does NOT bold existing "hello"
    canvas.controller.set_caret(p.id, plen(p))
    canvas.toggle_character_format("bold")
    assert canvas.controller.pending_r_pr is not None
    assert canvas.controller.pending_r_pr.b is True
    assert not p.runs[0].r_pr.b

    # Typing / IME commit applies pending bold to new Chinese text only
    ev = QInputMethodEvent()
    ev.setCommitString("加粗")
    canvas.inputMethodEvent(ev)
    assert ptext(p) == "hello加粗"
    assert not p.runs[0].r_pr.b
    assert p.runs[-1].text == "加粗"
    assert p.runs[-1].r_pr.b is True

    # Caret strictly inside Latin word formats only that word
    doc2 = Document()
    doc2.main.blocks = [Paragraph(runs=[TextItem("alpha beta")])]
    reindex(doc2)
    canvas.set_document(doc2)
    p2 = doc2.main.paras[0]
    canvas.controller.set_caret(p2.id, 2)  # inside "alpha"
    canvas.toggle_character_format("italic")
    assert p2.runs[0].text == "alpha" and p2.runs[0].r_pr.i is True
    assert p2.runs[1].text == " beta" and not p2.runs[1].r_pr.i


def test_quire_search_adapter_syncs_after_set_document_and_is_undoable(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()

    new_doc = Document()
    new_doc.main.blocks = [Paragraph(runs=[TextItem("目标关键词 测试 关键词")])]
    reindex(new_doc)
    win.writer_view.canvas_view.set_document(new_doc)

    opts = SearchOptions(text="关键词", replace_text="新词")
    matches = win.search_adapter.find_all(opts)
    assert len(matches) == 2

    count = win.search_adapter.replace_all(opts)
    assert count == 2
    assert ptext(new_doc.main.paras[0]) == "目标新词 测试 新词"
    assert win.writer_view.canvas_view.can_undo()
    win.writer_view.canvas_view.undo()
    assert ptext(new_doc.main.paras[0]) == "目标关键词 测试 关键词"
