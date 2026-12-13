# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#622: promote/demote, language, text clipboard, reset formatting, Tab, autofit,
text context menu, Format > Paragraph, speaker notes and the default font option."""

from __future__ import annotations

import re

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPointF, Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent, QTextCursor
from PySide6.QtWidgets import QApplication, QDialog, QInputDialog, QMenu

from atboffice.modules.presentation.models.shape import PlaceholderInfo, Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.text_editor import (
    PROP_BULLET_TYPE,
    PROP_LOGICAL_FONT_SIZE,
)
from atboffice.ui.shell.lectern_window import LecternWindow


def _body(*texts: str, bullet: bool = False) -> TextBody:
    paras = []
    for t in texts:
        props = {"bu": {"t": "char", "ch": "•"}} if bullet else {}
        paras.append(Paragraph(level=0, props=props, runs=[TextRun(text=t)]))
    return TextBody(paragraphs=paras)


@pytest.fixture
def win(qapp):
    window = LecternWindow()
    window.resize(1200, 800)
    window.show()
    ws = window.presentation_view.workspace
    slide = ws.current_slide
    slide.shapes[:] = [
        Shape(id="t", type="text", x=100, y=100, w=300, h=80, text=_body("alpha", "beta")),
        Shape(id="b", type="text", x=100, y=250, w=300, h=80, text=_body("one", bullet=True)),
    ]
    ws.scene.load_slide(slide)
    window.history.reset()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()


def _ws(win):
    return win.presentation_view.workspace


def _item(win, sid: str):
    return _ws(win).scene.get_shape_item(sid)


def _select(win, *ids: str) -> None:
    scene = _ws(win).scene
    scene.clearSelection()
    for sid in ids:
        _item(win, sid).setSelected(True)


def _settle(win) -> None:
    QApplication.processEvents()
    win.history.flush()


def _edit(win, sid: str):
    _select(win, sid)
    return _item(win, sid).start_text_editing()


def _select_all_text(ed) -> None:
    cursor = ed.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    ed.setTextCursor(cursor)


def _key(ed, key: Qt.Key, text: str = "", mods=Qt.KeyboardModifier.NoModifier) -> None:
    ed.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, mods, text))


# ---------------------------------------------------------------- P17 promote / demote
def test_demote_applies_to_a_selected_shape(win):
    _select(win, "t")
    win.action_registry.trigger_action("demote")
    _settle(win)
    model = _item(win, "t").model
    assert [p.level for p in model.text.paragraphs] == [1, 1]
    assert win.is_modified is True
    win.action_registry.trigger_action("promote")
    assert [p.level for p in model.text.paragraphs] == [0, 0]


def test_promote_with_nothing_to_change_leaves_document_clean(win):
    _ws(win).scene.clearSelection()
    win.action_registry.trigger_action("promote")
    assert win.is_modified is False
    _select(win, "t")  # already at the top level
    win.action_registry.trigger_action("promote")
    assert win.is_modified is False


def test_demote_is_undoable(win):
    _select(win, "t")
    win.action_registry.trigger_action("demote")
    _settle(win)
    win.undo()
    _settle(win)
    assert [p.level for p in _ws(win).current_slide.shapes[0].text.paragraphs] == [0, 0]


# ---------------------------------------------------------------- P17 language
def _choose_language(monkeypatch, label: str) -> None:
    from atboffice.ui.shell import lectern_commands

    def _get_item(*_args, **_kwargs):
        labels = _args[3]
        assert label in labels
        return label, True

    monkeypatch.setattr(lectern_commands.QInputDialog, "getItem", staticmethod(_get_item))


def test_set_language_marks_selected_shape_only(win, monkeypatch):
    _choose_language(monkeypatch, "Français")
    _select(win, "t")
    win.action_registry.trigger_action("tools_language")
    t_runs = [r for p in _item(win, "t").model.text.paragraphs for r in p.runs]
    b_runs = [r for p in _item(win, "b").model.text.paragraphs for r in p.runs]
    assert {r.lang for r in t_runs} == {"fr-FR"}
    assert {r.lang for r in b_runs} == {None}
    assert "proofing_lang" not in win.presentation_view.presentation.props
    assert win.is_modified is True


def test_set_language_marks_only_the_selected_characters(win, monkeypatch):
    _choose_language(monkeypatch, "Deutsch")
    ed = _edit(win, "t")
    cursor = ed.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(3, QTextCursor.MoveMode.KeepAnchor)
    ed.setTextCursor(cursor)
    win.action_registry.trigger_action("tools_language")
    body = ed.to_text_body()
    runs = body.paragraphs[0].runs
    assert [(r.text, r.lang) for r in runs] == [("alp", "de-DE"), ("ha", None)]


def test_set_language_needs_a_selection(win, monkeypatch):
    called = []
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **k: called.append(1) or ("", False))
    _ws(win).scene.clearSelection()
    win.action_registry.trigger_action("tools_language")
    assert not called
    assert win.is_modified is False


def test_run_language_survives_save_and_load(tmp_path):
    from atboffice.modules.presentation.io.pptx_reader import read_pptx
    from atboffice.modules.presentation.io.pptx_writer import write_pptx
    from atboffice.modules.presentation.models.presentation import Presentation

    pres = Presentation.create_new()
    slide = pres.slides[0]
    slide.shapes[:] = [
        Shape(
            id="t",
            type="text",
            x=10,
            y=10,
            w=200,
            h=50,
            text=TextBody(paragraphs=[Paragraph(runs=[TextRun(text="Bonjour", lang="fr-FR")])]),
        )
    ]
    path = tmp_path / "lang.pptx"
    write_pptx(pres, path)
    loaded = read_pptx(path)
    runs = [
        r for sh in loaded.slides[0].shapes if sh.text for p in sh.text.paragraphs for r in p.runs
    ]
    assert [(r.text, r.lang) for r in runs if r.text] == [("Bonjour", "fr-FR")]


# ---------------------------------------------------------------- P18 text clipboard
def test_copied_text_uses_newlines_and_carries_html(win):
    ed = _edit(win, "t")
    _select_all_text(ed)
    ed.copy()
    mime = QGuiApplication.clipboard().mimeData()
    assert mime.text() == "alpha\nbeta"
    assert " " not in mime.text()
    assert mime.hasHtml()


def test_canvas_copy_while_editing_uses_the_editor(win):
    ed = _edit(win, "t")
    _select_all_text(ed)
    _ws(win).canvas_view.copy()
    assert QGuiApplication.clipboard().mimeData().hasHtml()


def test_rich_paste_keeps_character_formatting(win):
    mime = QMimeData()
    mime.setHtml("<p><b>Bold</b> plain <span style='color:#ff0000'>red</span></p>")
    mime.setText("Bold plain red")
    QGuiApplication.clipboard().setMimeData(mime)
    ed = _edit(win, "b")
    cursor = ed.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    ed.setTextCursor(cursor)
    ed.paste()
    body = ed.to_text_body()
    assert body.paragraphs[0].plain_text == "oneBold plain red"
    runs = {r.text: r for r in body.paragraphs[0].runs}
    assert runs["Bold"].bold is True
    assert runs[" plain "].bold is False
    assert runs["red"].color.upper() == "#FF0000"
    # The pasted text stays in the bulleted paragraph it landed in.
    assert body.paragraphs[0].props["bu"]["t"] == "char"
    block = ed.document().firstBlock()
    frag = list(_fragments(block))[-1]
    assert frag.charFormat().hasProperty(PROP_LOGICAL_FONT_SIZE)


def _fragments(block):
    it = block.begin()
    while not it.atEnd():
        yield it.fragment()
        it += 1


# ---------------------------------------------------------------- P18 reset formatting
def test_reset_formatting_uses_the_theme_font_and_colour(win):
    pres = win.presentation_view.presentation
    design = pres.get_design_for_slide(_ws(win).current_slide)
    design.fonts["minor"] = "Georgia"
    design.colors.dk1 = "#123456"
    ed = _edit(win, "t")
    _select_all_text(ed)
    ed.set_font_family("Courier New")
    ed.set_font_color("#FF0000")
    _select_all_text(ed)
    ed.reset_formatting()
    run = ed.to_text_body().paragraphs[0].runs[0]
    assert run.font == "Georgia"
    assert run.color.upper() == "#123456"


def test_reset_formatting_in_a_title_uses_the_heading_font(win):
    design = win.presentation_view.presentation.get_design_for_slide(_ws(win).current_slide)
    design.fonts["major"] = "Impact"
    model = _item(win, "t").model
    model.placeholder = PlaceholderInfo(type="title")
    ed = _edit(win, "t")
    _select_all_text(ed)
    ed.reset_formatting()
    assert ed.to_text_body().paragraphs[0].runs[0].font == "Impact"


# ---------------------------------------------------------------- P18 Tab
def test_tab_in_plain_text_types_a_tab(win):
    ed = _edit(win, "t")
    cursor = ed.textCursor()
    cursor.setPosition(0)
    ed.setTextCursor(cursor)
    _key(ed, Qt.Key.Key_Tab, "\t")
    body = ed.to_text_body()
    assert body.paragraphs[0].plain_text == "\talpha"
    assert body.paragraphs[0].level == 0


def test_tab_in_bulleted_text_demotes(win):
    ed = _edit(win, "b")
    assert ed.textCursor().blockFormat().property(PROP_BULLET_TYPE) == "char"
    _key(ed, Qt.Key.Key_Tab, "\t")
    body = ed.to_text_body()
    assert body.paragraphs[0].level == 1
    assert body.paragraphs[0].plain_text == "one"
    _key(ed, Qt.Key.Key_Backtab, "", Qt.KeyboardModifier.ShiftModifier)
    assert ed.to_text_body().paragraphs[0].level == 0


# ---------------------------------------------------------------- P18 autofit
def test_autofit_growth_updates_the_items_bounds(win):
    model = _item(win, "t").model
    model.text.autofit = "shape"
    item = _item(win, "t")
    ed = _edit(win, "t")
    cursor = ed.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    for _ in range(6):
        cursor.insertBlock()
        cursor.insertText("more text")
    ed.setTextCursor(cursor)
    ed.apply_autofit("shape")
    assert model.h > 80
    assert item.boundingRect().height() >= model.h - 0.5
    # The scene's index knows the new size: the grown area hits the shape.
    probe = QPointF(model.x + model.w / 2, model.y + model.h - 4)
    tops = []
    for hit in _ws(win).scene.items(probe):
        while hit.parentItem() is not None:
            hit = hit.parentItem()
        tops.append(hit)
    assert item in tops


# ---------------------------------------------------------------- P19 context menu
def _plain(text: str) -> str:
    return re.sub(r"\(&.\)|&", "", text)


def test_text_context_menu_offers_font_paragraph_bullets_hyperlink(win, monkeypatch):
    ed = _edit(win, "t")
    menu = QMenu()
    ed._populate_context_menu(menu)
    labels = {_plain(a.text()): a for a in menu.actions() if a.text()}
    for label in ("字体...", "段落...", "项目符号", "超链接..."):
        assert label in labels, label
    fired = []
    monkeypatch.setattr(win.action_registry, "trigger_action", lambda aid: fired.append(aid))
    labels["段落..."].trigger()
    labels["字体..."].trigger()
    assert fired == ["format_paragraph", "format_font"]


# ---------------------------------------------------------------- P19 paragraph dialog
def test_format_paragraph_opens_a_full_dialog(win, monkeypatch):
    from atboffice.modules.presentation.dialogs import paragraph_dialog

    seen = {}

    def _exec(dlg):
        seen["dialog"] = dlg
        dlg.combo_align.setCurrentIndex(1)  # centre
        dlg.spin_space_before.setValue(6.0)
        dlg.spin_space_after.setValue(12.0)
        dlg.combo_line.setCurrentIndex(4)  # exactly
        dlg.spin_at.setValue(20.0)
        dlg.combo_special.setCurrentIndex(1)  # first line
        dlg.spin_by.setValue(18.0)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(paragraph_dialog.LecternParagraphDialog, "exec", _exec)
    _select(win, "t")
    win.action_registry.trigger_action("format_paragraph")
    assert isinstance(seen["dialog"], paragraph_dialog.LecternParagraphDialog)
    for para in _item(win, "t").model.text.paragraphs:
        assert para.props["algn"] == "ctr"
        assert para.props["spcBef"] == {"pts": 6.0}
        assert para.props["spcAft"] == {"pts": 12.0}
        assert para.props["lnSpc"] == {"pts": 20.0}
        assert para.props["indent"] == 18.0
    assert win.is_modified is True


def test_paragraph_dialog_leaves_untouched_settings_alone(win, monkeypatch):
    from atboffice.modules.presentation.dialogs import paragraph_dialog

    model = _item(win, "b").model
    model.text.paragraphs[0].props["spcBef"] = {"pct": 20.0}

    def _exec(dlg):
        dlg.combo_align.setCurrentIndex(2)  # right
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(paragraph_dialog.LecternParagraphDialog, "exec", _exec)
    _select(win, "b")
    win.action_registry.trigger_action("format_paragraph")
    props = model.text.paragraphs[0].props
    assert props["algn"] == "r"
    assert props["spcBef"] == {"pct": 20.0}
    assert "marL" not in props and "indent" not in props


def test_paragraph_dialog_reads_existing_settings(qapp):
    from atboffice.modules.presentation.dialogs.paragraph_dialog import LecternParagraphDialog

    dlg = LecternParagraphDialog(
        {"algn": "just", "marL": 36.0, "indent": -18.0, "lnSpc": {"pct": 150.0}}
    )
    assert dlg.combo_align.currentIndex() == 3
    assert dlg.spin_before_text.value() == 36.0
    assert dlg.combo_special.currentIndex() == 2
    assert dlg.spin_by.value() == 18.0
    assert dlg.combo_line.currentIndex() == 1
    assert dlg.paragraph_props()["indent"] == -18.0


# ---------------------------------------------------------------- P19 notes
def test_speaker_notes_use_a_multi_line_editor(win, monkeypatch):
    from atboffice.ui.shell import lectern_commands

    calls = []

    def _multi(*args, **kwargs):
        calls.append(args)
        return "line one\nline two", True

    monkeypatch.setattr(lectern_commands.QInputDialog, "getMultiLineText", staticmethod(_multi))
    monkeypatch.setattr(
        lectern_commands.QInputDialog,
        "getText",
        staticmethod(lambda *a, **k: pytest.fail("single-line input used for notes")),
    )
    win.action_registry.trigger_action("speakerNotes")
    assert calls
    assert _ws(win).current_slide.notes == "line one\nline two"


# ---------------------------------------------------------------- P17 default font
def test_default_font_option_applies_to_new_decks(qapp, monkeypatch):
    from atboffice.core import settings as settings_mod

    monkeypatch.setattr(settings_mod.AppSettings, "get_default_font", lambda self: ("Verdana", 20))
    window = LecternWindow()
    try:
        pres = window.presentation_view.presentation
        assert {d.fonts["minor"] for d in pres.designs.values()} == {"Verdana"}
        assert window.is_modified is False
    finally:
        window.set_modified(False)
        window.close()
