# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#611: Outline view edits map to slides structurally and never move or lose content."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QTextCursor
from PySide6.QtWidgets import QApplication, QMessageBox

from atboffice.modules.presentation.models.designs import build_design
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import create_slide
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.workspace import LecternWorkspace, OutlineEditorWidget


def _deck() -> Presentation:
    pres = Presentation(title="Outline")
    design = build_design("default", pres.w, pres.h)
    pres.designs = {design.id: design}
    pres.slides = []
    for title, bullets in (("One", ["a1", "a2"]), ("Two", ["b1"]), ("Three", ["c1"])):
        slide = create_slide("text", design)
        slide.shapes[0].text = TextBody.from_plain_text(title)
        slide.shapes[1].text = TextBody(
            paragraphs=[Paragraph(level=0, runs=[TextRun(text=b)]) for b in bullets]
        )
        pres.slides.append(slide)
    return pres


def _titles(pres: Presentation) -> list[str]:
    return [OutlineEditorWidget._slide_outline(s)[0] for s in pres.slides]


def _bullets(pres: Presentation, idx: int) -> list[tuple[int, str]]:
    return list(OutlineEditorWidget._slide_outline(pres.slides[idx])[1])


@pytest.fixture
def outline(qtbot):
    widget = OutlineEditorWidget()
    qtbot.addWidget(widget)
    pres = _deck()
    widget.reload(pres)
    return widget, pres


def _caret_to_block(widget: OutlineEditorWidget, block_num: int, at_end: bool = False) -> None:
    block = widget.editor.document().findBlockByNumber(block_num)
    c = widget.editor.textCursor()
    c.setPosition(block.position() + (block.length() - 1 if at_end else 0))
    widget.editor.setTextCursor(c)


def _key(widget: OutlineEditorWidget, key, mods=Qt.KeyboardModifier.NoModifier, text=""):
    QApplication.sendEvent(widget.editor, QKeyEvent(QEvent.Type.KeyPress, key, mods, text))


def test_deleting_header_asks_and_no_keeps_slide(outline, monkeypatch):
    widget, pres = outline
    asked: list[str] = []

    def no(*args, **kwargs):
        asked.append(args[2])
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", no)
    text = widget.to_plain_text().replace("[2] Two\n", "")
    widget.editor.setPlainText(text)
    widget.flush_pending_edits()
    assert asked, "deleting a slide header must ask"
    assert _titles(pres) == ["One", "Two", "Three"]
    assert _bullets(pres, 0) == [(0, "a1"), (0, "a2")]
    assert "[2] Two" in widget.to_plain_text()


def test_deleting_header_with_yes_removes_slide_explicitly(outline, monkeypatch):
    widget, pres = outline
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    widget.editor.setPlainText(widget.to_plain_text().replace("[2] Two\n", ""))
    widget.flush_pending_edits()
    assert _titles(pres) == ["One", "Three"]
    assert _bullets(pres, 0) == [(0, "a1"), (0, "a2"), (0, "b1")]
    assert widget.to_plain_text().splitlines()[0] == "[1] One"
    assert "[2] Three" in widget.to_plain_text()


def test_backspace_at_header_start_asks_before_deleting(outline, monkeypatch):
    widget, pres = outline
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    header_block = widget.to_plain_text().splitlines().index("[2] Two")
    _caret_to_block(widget, header_block)
    _key(widget, Qt.Key.Key_Backspace)
    widget.flush_pending_edits()
    assert _titles(pres) == ["One", "Two", "Three"]
    assert _bullets(pres, 0) == [(0, "a1"), (0, "a2")]


def test_tab_and_shift_tab_change_levels_without_tab_chars(outline):
    widget, pres = outline
    _caret_to_block(widget, 2, at_end=True)  # "    • a2"
    _key(widget, Qt.Key.Key_Tab)
    assert "\t" not in widget.to_plain_text()
    assert _bullets(pres, 0) == [(0, "a1"), (1, "a2")]
    _key(widget, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
    assert _bullets(pres, 0) == [(0, "a1"), (0, "a2")]


def test_new_title_line_creates_slide(outline):
    widget, pres = outline
    lines = widget.to_plain_text().splitlines()
    idx = lines.index("[3] Three")
    lines.insert(idx, "Inserted")
    widget.editor.setPlainText("\n".join(lines))
    widget.flush_pending_edits()
    assert _titles(pres) == ["One", "Two", "Inserted", "Three"]
    new_slide = pres.slides[2]
    title_ph = OutlineEditorWidget._title_shape(new_slide)
    assert title_ph is not None and title_ph.placeholder.type == "title"
    assert "[3] Inserted" in widget.to_plain_text()


def test_enter_after_bullet_starts_bullet_at_same_level(outline):
    widget, pres = outline
    _caret_to_block(widget, 1, at_end=True)
    _key(widget, Qt.Key.Key_Return)
    widget.editor.textCursor().insertText("a1b")
    widget.flush_pending_edits()
    assert _titles(pres) == ["One", "Two", "Three"]
    assert _bullets(pres, 0) == [(0, "a1"), (0, "a1b"), (0, "a2")]


def test_edits_are_debounced_and_touch_only_changed_slides(outline, qtbot):
    widget, pres = outline
    before = [pres.slides[i].shapes[1].text for i in (1, 2)]
    widget.editor.setPlainText(widget.to_plain_text().replace("a1", "a1 edited"))
    assert _bullets(pres, 0)[0] == (0, "a1"), "a keystroke must not rewrite slides at once"
    qtbot.waitUntil(lambda: _bullets(pres, 0)[0] == (0, "a1 edited"), timeout=2000)
    after = [pres.slides[i].shapes[1].text for i in (1, 2)]
    assert all(a is b for a, b in zip(before, after, strict=True))


def test_title_comes_only_from_title_placeholder(qtbot):
    pres = _deck()
    slide = pres.slides[0]
    slide.shapes = [
        Shape(id="pic", type="picture", name="Picture"),
        *[sh for sh in slide.shapes if sh.placeholder and sh.placeholder.type == "body"],
    ]
    widget = OutlineEditorWidget()
    qtbot.addWidget(widget)
    widget.reload(pres)
    assert widget.to_plain_text().splitlines()[0] == "[1] "
    widget.update_slide_title(0, "Fresh")
    title_ph = OutlineEditorWidget._title_shape(slide)
    assert title_ph is not None and title_ph is not slide.shapes[0]
    assert (title_ph.x, title_ph.y) != (0.0, 0.0)
    assert slide.shapes[0].id == "pic" and slide.shapes[0].text is None


def test_workspace_refreshes_thumbnails_when_outline_adds_slide(qtbot):
    pres = _deck()
    ws = LecternWorkspace(presentation=pres)
    qtbot.addWidget(ws)
    edited: list[str] = []
    ws.content_edited.connect(edited.append)
    outline_w = ws.outline_editor
    outline_w.editor.moveCursor(QTextCursor.MoveOperation.End)
    outline_w.editor.setPlainText(outline_w.to_plain_text() + "\nFour")
    outline_w.flush_pending_edits()
    assert len(pres.slides) == 4
    assert ws.thumbnail_list.count() == 4
    assert "outline" in edited


def test_save_applies_outline_text_still_waiting_for_pause(qapp, tmp_path):
    from atboffice.modules.presentation.io.pptx_reader import read_pptx
    from atboffice.ui.shell.lectern_window import LecternWindow

    win = LecternWindow()
    outline_w = win.presentation_view.workspace.outline_editor
    outline_w.reload(win.presentation)
    lines = outline_w.to_plain_text().splitlines()
    lines[0] = "[1] Saved Title"
    outline_w.editor.setPlainText("\n".join(lines))
    target = tmp_path / "deck.pptx"
    assert win.do_save(target)
    loaded = read_pptx(target)
    assert OutlineEditorWidget._slide_outline(loaded.slides[0])[0] == "Saved Title"
    win.set_modified(False)
    win.close()
