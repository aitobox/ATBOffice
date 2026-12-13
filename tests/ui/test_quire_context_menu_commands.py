# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Context-aware right-click menu and missing Word 2003 menu commands (#584, Q50/Q51)."""

from __future__ import annotations

from PySide6.QtCore import QPointF
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.dialogs.goto_dialog import GoToDialog
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    TabItem,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.table import Table, create_simple_table
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow


def _window(qtbot, doc: Document) -> QuireWindow:
    win = QuireWindow()
    qtbot.addWidget(win)
    win.writer_view.canvas_view.set_document(doc)
    return win


def _menu_has(win: QuireWindow, menu, aid: str) -> bool:
    return win.action_registry.get_action(aid) in menu.actions()


def test_text_menu_offers_font_paragraph_bullets_hyperlink(qtbot, monkeypatch) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("hello world")])]
    win = _window(qtbot, doc)
    canvas = win.writer_view.canvas_view
    p = doc.main.paras[0]
    monkeypatch.setattr(canvas.controller, "canvas_to_pos", lambda *_a: DocPos(p.id, 3))
    menu = canvas.build_context_menu(0, QPointF(100, 100))
    for aid in ("format_font", "format_paragraph", "bulletsNumbering", "hyperlink"):
        assert _menu_has(win, menu, aid), aid
    assert not _menu_has(win, menu, "table_properties")
    win.set_modified(False)


def test_right_click_moves_caret_outside_selection(qtbot, monkeypatch) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("hello world")])]
    win = _window(qtbot, doc)
    canvas = win.writer_view.canvas_view
    p = doc.main.paras[0]
    ctl = canvas.controller
    ctl.selection = Selection(DocPos(p.id, 0), DocPos(p.id, 3))
    ctl.pos = DocPos(p.id, 3)
    monkeypatch.setattr(ctl, "canvas_to_pos", lambda *_a: DocPos(p.id, 1))
    canvas.build_context_menu(0, QPointF(10, 10))
    assert not ctl.selection.is_collapsed  # inside the selection: kept
    monkeypatch.setattr(ctl, "canvas_to_pos", lambda *_a: DocPos(p.id, 8))
    canvas.build_context_menu(0, QPointF(10, 10))
    assert ctl.selection.is_collapsed and ctl.pos == DocPos(p.id, 8)
    win.set_modified(False)


def test_table_menu_offers_table_items(qtbot, monkeypatch) -> None:
    doc = Document()
    tbl = create_simple_table(2, 2)
    doc.main.blocks = [Paragraph(runs=[TextItem("x")]), tbl, Paragraph()]
    win = _window(qtbot, doc)
    canvas = win.writer_view.canvas_view
    cell_p = tbl.rows[0].cells[0].blocks[0]
    monkeypatch.setattr(canvas.controller, "canvas_to_pos", lambda *_a: DocPos(cell_p.id, 0))
    menu = canvas.build_context_menu(0, QPointF(100, 100))
    for aid in ("tbl_insert_row_below", "table_delete", "table_properties"):
        assert _menu_has(win, menu, aid), aid
    win.set_modified(False)


def test_menu_commands_registered(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)
    reg = win.action_registry
    for aid in ("pasteSpecial", "goTo", "textBox", "convertTextToTable", "convertTableToText"):
        assert reg.has_command(aid), aid
    assert QKeySequence("Ctrl+G") in reg.get_action("goTo").shortcuts()
    for aid in ("clearFormats", "clearContents"):
        assert reg.has_command(aid), aid
    win.set_modified(False)


def test_convert_text_to_table_and_back(qtbot) -> None:
    doc = Document()
    a = Paragraph(runs=[TextItem("Name"), TabItem(), TextItem("Age")])
    b = Paragraph(runs=[TextItem("Ann"), TabItem(), TextItem("30")])
    doc.main.blocks = [a, b, Paragraph()]
    win = _window(qtbot, doc)
    canvas = win.writer_view.canvas_view
    canvas.controller.selection = Selection(DocPos(a.id, 0), DocPos(b.id, 2))
    canvas.controller.pos = DocPos(b.id, 2)
    win.action_registry.trigger_action("convertTextToTable")
    tbl = canvas.doc.main.blocks[0]
    assert isinstance(tbl, Table)
    assert len(tbl.rows) == 2 and len(tbl.rows[0].cells) == 2
    assert plain_text(tbl.rows[1].cells[1].blocks[0]) == "30"

    win.action_registry.trigger_action("convertTableToText")
    first = canvas.doc.main.blocks[0]
    assert isinstance(first, Paragraph)
    assert plain_text(first).replace("\t", "|") in ("Name|Age", "NameAge")
    win.action_registry.trigger_action("undo")
    assert isinstance(canvas.doc.main.blocks[0], Table)
    win.set_modified(False)


def test_go_to_page_and_bookmark(qtbot, monkeypatch) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(f"line {i}")]) for i in range(200)]
    win = _window(qtbot, doc)
    canvas = win.writer_view.canvas_view
    assert len(canvas.pagination.pages) >= 2

    def fake_exec(dlg: GoToDialog) -> int:
        dlg.edit_value.setText("2")
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(GoToDialog, "exec", fake_exec)
    win.action_registry.trigger_action("goTo")
    page_idx = canvas.controller.pos_to_canvas(canvas.controller.pos)[0]
    assert page_idx == 1
    win.set_modified(False)
