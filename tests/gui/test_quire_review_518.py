# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Track Changes recording and the comments edit/reply workflow (#518)."""

from __future__ import annotations

import re
import zipfile
from typing import Any

import pytest
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, plain_text
from atboffice.modules.writer.models.revision import comment_text, has_revisions, list_revisions
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.modules.writer.views.review_pane import CommentEditDialog
from atboffice.ui.shell.quire_window import QuireWindow


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1100, 800)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _doc(text: str = "Hello world") -> Document:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text)])]
    return doc


def _canvas(quire: QuireWindow, doc: Document | None = None) -> Any:
    canvas = quire.writer_view.canvas_view
    canvas.set_document(doc or _doc())
    canvas.controller.revision_author = "Ann"
    return canvas


def _para(canvas: Any) -> Paragraph:
    return canvas.doc.main.blocks[0]


def _types(canvas: Any) -> list[str]:
    return [r.type for r in list_revisions(canvas.doc)]


def test_typing_and_deleting_with_track_changes_records_revisions(quire) -> None:
    canvas = _canvas(quire)
    quire.action_registry.trigger_action("trackChanges")
    assert canvas.controller.tracking()
    ctl = canvas.controller
    ctl.set_pos(DocPos(_para(canvas).id, 5))
    ctl.insert_text(" there")
    assert _types(canvas) == ["ins"]
    ins = list_revisions(canvas.doc)[0]
    assert ins.text == " there" and ins.stamp.author == "Ann"

    ctl.delete_backspace()  # removes the author's own insertion for real
    assert plain_text(_para(canvas)) == "Hello ther world"
    assert list_revisions(canvas.doc)[0].text == " ther"

    ctl.set_pos(DocPos(_para(canvas).id, len("Hello ther ")))
    ctl.delete_forward()  # original text stays, marked deleted
    revs = list_revisions(canvas.doc)
    assert [r.type for r in revs] == ["ins", "del"] and revs[1].text == "w"
    assert "world" in plain_text(_para(canvas))

    ctl.selection = Selection(DocPos(_para(canvas).id, 0), DocPos(_para(canvas).id, 5))
    ctl.pos = ctl.selection.focus
    ctl.delete_selection()
    assert list_revisions(canvas.doc)[0].type == "del"
    assert plain_text(_para(canvas)).startswith("Hello")

    ctl.set_pos(DocPos(_para(canvas).id, len(plain_text(_para(canvas)))))
    ctl.insert_paragraph_break()
    assert "mins" in _types(canvas)

    quire.undo()
    assert "mins" not in _types(canvas)


def test_formatting_with_track_changes_records_the_old_formatting(quire, qtbot, tmp_path) -> None:
    canvas = _canvas(quire)
    canvas.doc.settings["track"] = True
    ctl = canvas.controller
    ctl.selection = Selection(DocPos(_para(canvas).id, 0), DocPos(_para(canvas).id, 5))
    ctl.pos = ctl.selection.focus
    canvas.toggle_character_format("bold")
    chg = [r for r in list_revisions(canvas.doc) if r.type == "chg"]
    assert chg and chg[0].stamp.old.get("b") in (False, None)

    ctl.set_pos(DocPos(_para(canvas).id, 11))
    ctl.insert_text("!")
    out = tmp_path / "tracked.docx"
    assert quire.save_file(out, confirm_overwrite=False) is True
    xml = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert "<w:ins " in xml and "<w:rPrChange " in xml
    ids = re.findall(r'<w:(?:ins|del|rPrChange) w:id="(\d+)"', xml)
    assert len(ids) == len(set(ids))  # unique revision ids

    other = QuireWindow()
    qtbot.addWidget(other)
    try:
        assert other.open_file(out) is True
        types = {r.type for r in list_revisions(other.writer_view.canvas_view.doc)}
        assert {"ins", "chg"} <= types
    finally:
        other.set_modified(False)
        other.close()


def test_accept_and_reject_act_on_the_revision_at_the_caret(quire) -> None:
    canvas = _canvas(quire, _doc("aaa bbb"))
    canvas.doc.settings["track"] = True
    ctl = canvas.controller
    ctl.set_pos(DocPos(_para(canvas).id, 3))
    ctl.insert_text("1")
    ctl.set_pos(DocPos(_para(canvas).id, 8))
    ctl.insert_text("2")
    assert [r.text for r in list_revisions(canvas.doc)] == ["1", "2"]
    canvas.doc.settings["track"] = False

    ctl.set_pos(DocPos(_para(canvas).id, 8))
    assert quire.action_registry.is_enabled("rejectChange")
    canvas.reject_current_revision()
    assert plain_text(_para(canvas)) == "aaa1 bbb"
    assert [r.text for r in list_revisions(canvas.doc)] == ["1"]
    ctl.set_pos(DocPos(_para(canvas).id, 0))
    canvas.accept_current_revision()
    assert not list_revisions(canvas.doc)
    assert plain_text(_para(canvas)) == "aaa1 bbb"


def test_revision_actions_enabled_for_opened_documents_with_revisions(quire, tmp_path) -> None:
    canvas = _canvas(quire)
    canvas.doc.settings["track"] = True
    canvas.controller.insert_text("x")
    canvas.doc.settings["track"] = False
    assert has_revisions(canvas.doc)
    quire._sync_toolbar_states()
    assert quire.action_registry.is_enabled("acceptChange")


def _stub_comment_dialog(monkeypatch: Any, text: str | None) -> None:
    def fake_exec(dlg: CommentEditDialog) -> int:
        if text is None:
            return QDialog.DialogCode.Rejected
        dlg.editor.setPlainText(text)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(CommentEditDialog, "exec", fake_exec)


def test_insert_edit_reply_and_delete_comments(quire, monkeypatch) -> None:
    canvas = _canvas(quire)
    view = quire.writer_view
    _stub_comment_dialog(monkeypatch, None)
    quire.action_registry.trigger_action("insertComment")
    assert not canvas.doc.comments  # cancelled: nothing inserted

    _stub_comment_dialog(monkeypatch, "Please check")
    quire.action_registry.trigger_action("insertComment")
    (cid,) = list(canvas.doc.comments)
    assert comment_text(canvas.doc.comments[cid]) == "Please check"

    _stub_comment_dialog(monkeypatch, "Checked")
    view.review_pane.comment_edit_requested.emit(cid)
    assert comment_text(canvas.doc.comments[cid]) == "Checked"

    _stub_comment_dialog(monkeypatch, "Thanks")
    view.review_pane.comment_reply_requested.emit(cid)
    replies = [c for c in canvas.doc.comments.values() if getattr(c, "parent", None) == cid]
    assert replies and comment_text(replies[0]) == "Thanks"

    quire.undo()  # undo reply
    assert len(canvas.doc.comments) == 1
    view.review_pane._handle_del_comment(cid)
    assert not canvas.doc.comments
    quire.undo()
    assert comment_text(canvas.doc.comments[cid]) == "Checked"


def test_review_pane_shows_loaded_comment_text_and_follows_open_and_new(
    quire, qtbot, tmp_path, monkeypatch
) -> None:
    _canvas(quire)
    _stub_comment_dialog(monkeypatch, "Loaded note")
    quire.action_registry.trigger_action("insertComment")
    out = tmp_path / "comments.docx"
    assert quire.save_file(out, confirm_overwrite=False) is True

    quire.new_file()
    pane = quire.writer_view.review_pane
    assert pane.doc is quire.writer_view.canvas_view.doc
    assert quire.open_file(out) is True
    assert pane.doc is quire.writer_view.canvas_view.doc
    pane.refresh_items()
    bodies = [
        pane.list_widget.itemWidget(pane.list_widget.item(i)).findChildren(object)
        for i in range(pane.list_widget.count())
    ]
    texts = [
        w.text()
        for group in bodies
        for w in group
        if hasattr(w, "text") and callable(w.text) and isinstance(w.text(), str)
    ]
    assert any("Loaded note" in t for t in texts)
    assert not any("Story(" in t for t in texts)
    if hasattr(quire, "styles_pane"):
        assert quire.styles_pane.doc is quire.writer_view.canvas_view.doc
