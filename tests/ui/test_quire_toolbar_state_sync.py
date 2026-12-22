# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Toolbar state follows effective formatting, toggles, zoom and language (#580)."""

from __future__ import annotations

import pytest

from atboffice.core.i18n import get_i18n_manager
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.quire_window import QuireWindow


def _window(qtbot, doc: Document | None = None) -> QuireWindow:
    win = QuireWindow()
    qtbot.addWidget(win)
    if doc is not None:
        win.writer_view.canvas_view.set_document(doc)
    return win


def _caret(win: QuireWindow, p: Paragraph, off: int) -> None:
    ctrl = win.writer_view.canvas_view.controller
    ctrl.pos = DocPos(p.id, off)
    ctrl.selection = Selection(DocPos(p.id, off), DocPos(p.id, off))


def _checked(win: QuireWindow, aid: str) -> bool:
    act = win.action_registry.get_action(aid)
    assert act is not None, aid
    return act.isChecked()


def test_bold_reflects_heading_style(qtbot) -> None:
    """Q34: B is on inside a heading whose style is bold; the style combo follows."""
    doc = Document()
    h = Paragraph(runs=[TextItem("Title")])
    h.p_pr.style = "Heading1"
    body = Paragraph(runs=[TextItem("body")])
    doc.main.blocks = [h, body]
    win = _window(qtbot, doc)
    styles = win.writer_view.canvas_view.doc.styles
    assert styles["Heading1"].r_pr.b  # the bundled heading style is bold

    _caret(win, h, 2)
    win._sync_toolbar_states()
    assert _checked(win, "bold")
    assert win.style_combo.currentData() == "Heading1"

    _caret(win, body, 2)
    win._sync_toolbar_states()
    assert not _checked(win, "bold")
    assert win.style_combo.currentData() == "Normal"
    win.set_modified(False)


def test_checkable_buttons_follow_state(qtbot) -> None:
    """Q35: showMarks, reviewing pane and rev_show_* reflect real state."""
    win = _window(qtbot)
    canvas = win.writer_view.canvas_view
    win._sync_toolbar_states()
    assert _checked(win, "rev_show_comments") == canvas.show_comments
    assert _checked(win, "rev_show_ins_del") == canvas.show_ins_del
    assert _checked(win, "showMarks") == canvas.show_formatting_marks

    canvas.show_formatting_marks = not canvas.show_formatting_marks
    canvas.show_comments = False
    win._sync_toolbar_states()
    assert _checked(win, "showMarks") == canvas.show_formatting_marks
    assert not _checked(win, "rev_show_comments")

    canvas.start_format_painter()
    win._sync_toolbar_states()
    assert _checked(win, "painter")
    canvas.stop_format_painter()
    win._sync_toolbar_states()
    assert not _checked(win, "painter")
    win.set_modified(False)


def test_zoom_combo_follows_zoom_commands(qtbot) -> None:
    """Q39: Zoom In/Out and Ctrl+wheel update the zoom combo."""
    win = _window(qtbot)
    canvas = win.writer_view.canvas_view
    canvas.set_zoom(1.0)
    canvas.zoom_in()
    assert win.zoom_combo.currentText() == f"{round(canvas.zoom * 100)}%"
    canvas.set_zoom(1.5)
    assert win.zoom_combo.currentText() == "150%"
    win.set_modified(False)


def test_page_width_fit_stays_active_on_resize(qtbot) -> None:
    win = _window(qtbot)
    win.show()
    canvas = win.writer_view.canvas_view
    canvas.refresh_layout()
    idx = win.zoom_combo.findData("page_width")
    win.zoom_combo.setCurrentIndex(idx)
    win._on_zoom_combo_changed(win.zoom_combo.itemText(idx))
    assert win._zoom_fit == "page_width"
    first = canvas.zoom
    win.resize(win.width() - 300, win.height())
    qtbot.wait(20)
    canvas.resized.emit()
    assert win._zoom_fit == "page_width"
    assert canvas.zoom != pytest.approx(first)
    # A manual zoom ends fit mode.
    canvas.set_zoom(1.0)
    assert win._zoom_fit is None
    win.set_modified(False)


def test_combos_work_after_language_switch(qtbot) -> None:
    """Q54: the style and zoom-fit entries still work after switching language."""
    mgr = get_i18n_manager()
    original = mgr.current_locale
    win = _window(qtbot)
    canvas = win.writer_view.canvas_view
    try:
        other = "en" if not original.startswith("en") else "zh-CN"
        mgr.set_locale(other)
        win.retranslate_ui()
        idx = win.style_combo.findData("Heading2")
        assert win.style_combo.itemText(idx) != ""
        win._on_style_combo_changed(win.style_combo.itemText(idx))
        p = canvas.doc.main.paras[0]
        assert p.p_pr.style == "Heading2"

        fit = win.zoom_combo.findData("whole_page")
        canvas.refresh_layout()
        win._on_zoom_combo_changed(win.zoom_combo.itemText(fit))
        assert win._zoom_fit == "whole_page"
    finally:
        mgr.set_locale(original)
        win.retranslate_ui()
    win.set_modified(False)


# --- #764: status bar word count and language, legacy check boxes --------------------

_WORD_DOCS = __import__("pathlib").Path(__file__).resolve().parents[1] / "docs" / "word" / "craft"


def test_status_bar_counts_words_and_shows_the_text_language_like_word(qtbot) -> None:
    """tdf123389: Word shows 23 words and English (US), from the document's w:lang."""
    from atboffice.modules.writer.io.docx_reader import read_docx

    doc = read_docx(_WORD_DOCS / "libreoffice__00028a1beb24__tdf123389.docx")
    win = _window(qtbot, doc)
    first = next(
        p for p in doc.main.paras if "2.345" in "".join(getattr(r, "text", "") for r in p.runs)
    )
    _caret(win, first, 1)
    win.update_status_fields()
    assert "23" in win.status_bar.field("words").text()
    assert win.status_bar.field("lang").text() == "en-US"


def test_status_bar_language_follows_east_asian_text(qtbot) -> None:
    """Beside an ideograph the status bar shows the run's East Asian language."""
    from atboffice.modules.writer.models.properties import RunProperties

    r_pr = RunProperties()
    r_pr.lang, r_pr.lang_explicit = "en-US", True
    r_pr.lang_ea, r_pr.lang_ea_explicit = "ja-JP", True
    p = Paragraph(runs=[TextItem("日本語", r_pr)])
    doc = Document()
    doc.main.blocks = [p]
    win = _window(qtbot, doc)
    _caret(win, p, 1)
    win.update_status_fields()
    assert win.status_bar.field("lang").text() == "ja-JP"


def test_legacy_form_check_boxes_are_drawn(qtbot) -> None:
    """tdf151548: FORMCHECKBOX fields show shaded boxes, not nothing, and take no offset."""
    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.layout.portions import (
        FORM_FIELD_SHADING,
        decompose_paragraph_to_portions,
    )

    doc = read_docx(_WORD_DOCS / "libreoffice__1c322d44a550__tdf151548_tabNavigation.docm")
    legacy_row = next(
        p
        for p in doc.main.blocks
        if "".join(getattr(r, "text", "") for r in getattr(p, "runs", [])).count("legacy") == 3
    )
    boxes = [pt for pt in decompose_paragraph_to_portions(legacy_row, doc) if pt.text == "\u2610"]
    assert len(boxes) == 3
    assert all(pt.length == 0 and pt.shading == FORM_FIELD_SHADING for pt in boxes)
