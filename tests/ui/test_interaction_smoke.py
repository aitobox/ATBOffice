# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cross-suite Qt interaction smoke tests (IME, focus return, dialogs, themes)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from atboffice.core.settings import get_app_settings
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, reindex
from atboffice.ui.dialogs.find_replace_dialog import FindReplaceDialog
from atboffice.ui.dialogs.theme_dialog import apply_theme_globally
from atboffice.ui.shell.base_window import BaseOfficeWindow
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow


def test_all_three_editors_enable_ime(qtbot) -> None:
    quire = QuireWindow()
    ledger = LedgerWindow()
    lectern = LecternWindow()
    for w in (quire, ledger, lectern):
        qtbot.addWidget(w)
        w.show()
        QApplication.processEvents()
        doc_w = w.document_widget()
        assert doc_w is not None
        assert doc_w.testAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
        assert doc_w.inputMethodQuery(Qt.InputMethodQuery.ImEnabled) is True


def test_toolbar_combo_returns_focus_and_delays_typing_commit(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    QApplication.processEvents()

    canvas = win.writer_view.canvas_view
    canvas.controller.insert_text("FocusCheck")
    p = canvas.doc.main.paras[0]
    canvas.controller.select_all()

    font_combo = win.font_combo
    assert font_combo is not None
    font_combo.setFocus()
    QApplication.processEvents()

    # Real user typing in lineEdit must NOT commit per keystroke
    le = font_combo.lineEdit()
    assert le is not None
    le.clear()
    qtbot.keyClicks(le, "Ari")
    assert p.runs[0].r_pr.font != "Ari"

    # Pressing Enter commits and returns focus to the document canvas
    le.clear()
    qtbot.keyClicks(le, "Arial")
    qtbot.keyClick(le, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert p.runs[0].r_pr.font == "Arial"
    assert win.focusWidget() is canvas

    # Selecting dropdown item (activated) also returns focus to document canvas
    size_combo = win.size_combo
    assert size_combo is not None
    size_combo.setFocus()
    idx = size_combo.findText("16")
    if idx >= 0:
        size_combo.setCurrentIndex(idx)
        size_combo.activated.emit(idx)
    QApplication.processEvents()
    assert win.focusWidget() is canvas


def test_find_replace_enter_fires_once_and_refocuses_on_close(qtbot) -> None:
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("one two one three one")])]
    reindex(doc)
    win.writer_view.canvas_view.set_document(doc)

    dlg = FindReplaceDialog(win.search_controller, parent=win)
    qtbot.addWidget(dlg)
    dlg.show_find()
    dlg.find_edit.setText("one")
    qtbot.keyClick(dlg.find_edit, Qt.Key.Key_Return)
    QApplication.processEvents()

    # Must land on FIRST match (offset 0..3), NOT skip to 2nd match!
    sel = win.writer_view.canvas_view.controller.selection
    start, end = sel.ordered_range(doc)
    assert (start.offset, end.offset) == (0, 3)

    dlg.close()
    QApplication.processEvents()
    assert win.focusWidget() is win.writer_view.canvas_view


def test_new_window_honors_saved_theme_and_hidden_ribbon_ignores_alt(qtbot) -> None:
    settings = get_app_settings()
    prev_theme = settings.get_value("theme/active_theme", "blue")
    try:
        settings.set_value("theme/active_theme", "paper2016")
        win = QuireWindow()
        qtbot.addWidget(win)
        assert win.is_ribbon_mode()
        assert win.ribbon_bar is not None

        # Switch back to classic: hidden RibbonBar must NOT open KeyTips on Alt release
        win.apply_theme("blue")
        assert not win.is_ribbon_mode()
        assert not win.ribbon_bar.isVisible()

        alt_press = QKeyEvent(
            QKeyEvent.Type.KeyPress, Qt.Key.Key_Alt, Qt.KeyboardModifier.AltModifier
        )
        alt_rel = QKeyEvent(
            QKeyEvent.Type.KeyRelease, Qt.Key.Key_Alt, Qt.KeyboardModifier.NoModifier
        )
        win.ribbon_bar.eventFilter(win, alt_press)
        handled = win.ribbon_bar.eventFilter(win, alt_rel)
        assert not handled
        assert win.ribbon_bar._keytip_level is None

        apply_theme_globally("blue")
        plain = BaseOfficeWindow()
        qtbot.addWidget(plain)
        assert plain.current_theme == "blue"
    finally:
        settings.set_value("theme/active_theme", prev_theme)
