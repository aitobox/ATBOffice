# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Font and Paragraph dialogs write only the fields the person changed (#578, Q29/Q30)."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.dialogs.font_dialog import FontDialog
from atboffice.modules.writer.dialogs.paragraph_dialog import ParagraphDialog
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.properties import (
    IndentProperties,
    RunProperties,
    SpacingProperties,
    TabStop,
)
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow

ACCEPTED = int(QDialog.DialogCode.Accepted)


def _window(qtbot, doc: Document) -> QuireWindow:
    win = QuireWindow()
    qtbot.addWidget(win)
    win.writer_view.canvas_view.set_document(doc)
    return win


def _select_all_of(win: QuireWindow, a: Paragraph, b: Paragraph, end: int) -> None:
    ctrl = win.writer_view.canvas_view.controller
    ctrl.selection = Selection(DocPos(a.id, 0), DocPos(b.id, end))
    ctrl.pos = DocPos(b.id, end)


def _mixed_doc() -> tuple[Document, Paragraph]:
    doc = Document()
    p = Paragraph(
        runs=[
            TextItem("Big", r_pr=RunProperties(font="Arial", sz=20.0)),
            TextItem("small", r_pr=RunProperties(font="Georgia", sz=9.0, i=True)),
        ]
    )
    doc.main.blocks = [p]
    return doc, p


def test_font_dialog_keeps_mixed_formatting(qtbot, monkeypatch) -> None:
    doc, p = _mixed_doc()
    win = _window(qtbot, doc)
    _select_all_of(win, p, p, 8)

    def fake_exec(dlg: FontDialog) -> int:
        assert dlg.combo_latin_font.currentText() == ""  # mixed fonts show blank
        assert dlg.combo_size.currentText() == ""
        dlg.combo_style.setCurrentIndex(2)  # Bold only
        return ACCEPTED

    monkeypatch.setattr(FontDialog, "exec", fake_exec)
    win.open_font_dialog()

    texts = [r for r in p.runs if isinstance(r, TextItem)]
    assert [r.r_pr.font for r in texts] == ["Arial", "Georgia"]
    assert [r.r_pr.sz for r in texts] == [20.0, 9.0]
    assert all(r.r_pr.b for r in texts)
    win.set_modified(False)


def test_font_dialog_untouched_changes_nothing(qtbot, monkeypatch) -> None:
    doc, p = _mixed_doc()
    win = _window(qtbot, doc)
    _select_all_of(win, p, p, 8)
    monkeypatch.setattr(FontDialog, "exec", lambda dlg: ACCEPTED)
    win.open_font_dialog()
    texts = [r for r in p.runs if isinstance(r, TextItem)]
    assert [r.r_pr.font for r in texts] == ["Arial", "Georgia"]
    assert [bool(r.r_pr.i) for r in texts] == [False, True]
    win.set_modified(False)


def test_font_dialog_change_is_undoable(qtbot, monkeypatch) -> None:
    doc, p = _mixed_doc()
    win = _window(qtbot, doc)
    _select_all_of(win, p, p, 8)

    def fake_exec(dlg: FontDialog) -> int:
        dlg.combo_latin_font.setEditText("Verdana")
        return ACCEPTED

    monkeypatch.setattr(FontDialog, "exec", fake_exec)
    win.open_font_dialog()
    canvas = win.writer_view.canvas_view
    fonts = {r.r_pr.font for q in canvas.doc.main.paras for r in q.runs}
    assert fonts == {"Verdana"}
    win.action_registry.trigger_action("undo")
    fonts = [r.r_pr.font for q in canvas.doc.main.paras for r in q.runs]
    assert fonts == ["Arial", "Georgia"]
    win.set_modified(False)


def _para_doc() -> tuple[Document, Paragraph, Paragraph]:
    doc = Document()
    a = Paragraph(runs=[TextItem("first")])
    a.p_pr.ind = IndentProperties(left=36.0, left_explicit=True)
    a.p_pr.sp = SpacingProperties(before=0.0, before_auto=True, after=6.0, after_explicit=True)
    a.p_pr.tabs = [TabStop(pos=72.0)]
    b = Paragraph(runs=[TextItem("second")])
    b.p_pr.ind = IndentProperties(left=0.0, left_explicit=True, first_line=18.0)
    b.p_pr.sp = SpacingProperties(after=12.0)
    b.p_pr.tabs = [TabStop(pos=144.0)]
    doc.main.blocks = [a, b]
    return doc, a, b


def test_paragraph_dialog_writes_only_changed_fields(qtbot, monkeypatch) -> None:
    doc, a, b = _para_doc()
    win = _window(qtbot, doc)
    _select_all_of(win, a, b, 6)

    def fake_exec(dlg: ParagraphDialog) -> int:
        dlg.combo_align.setCurrentIndex(dlg.combo_align.findData("center"))
        return ACCEPTED

    monkeypatch.setattr(ParagraphDialog, "exec", fake_exec)
    win.open_paragraph_dialog()

    assert a.p_pr.jc == "center" and b.p_pr.jc == "center"
    # The second paragraph keeps its own indents, spacing and tabs.
    assert b.p_pr.ind.left == 0.0 and b.p_pr.ind.first_line == 18.0
    assert b.p_pr.sp.after == 12.0
    assert [t.pos for t in b.p_pr.tabs] == [144.0]
    # Flags survive on the first.
    assert a.p_pr.ind.left_explicit
    assert a.p_pr.sp.before_auto and a.p_pr.sp.after_explicit
    win.set_modified(False)


def test_paragraph_dialog_changed_indent_applies_to_all(qtbot, monkeypatch) -> None:
    doc, a, b = _para_doc()
    win = _window(qtbot, doc)
    _select_all_of(win, a, b, 6)

    def fake_exec(dlg: ParagraphDialog) -> int:
        dlg.spin_indent_right.setValue(24.0)
        return ACCEPTED

    monkeypatch.setattr(ParagraphDialog, "exec", fake_exec)
    win.open_paragraph_dialog()
    assert a.p_pr.ind.right == 24.0 and b.p_pr.ind.right == 24.0
    assert a.p_pr.ind.right_explicit and b.p_pr.ind.right_explicit
    assert a.p_pr.ind.left == 36.0 and b.p_pr.ind.first_line == 18.0
    win.set_modified(False)
