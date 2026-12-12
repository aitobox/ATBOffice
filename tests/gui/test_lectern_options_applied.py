# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#615: every saved Lectern option is read and applied."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from atboffice.core.settings import AppSettings
from atboffice.core.window_manager import WindowManager
from atboffice.modules.presentation.dialogs import LecternOptionsDialog
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.presentation.options import LECTERN_OPTIONS_KEY
from atboffice.modules.presentation.slideshow.slideshow_view import SlideShowView
from atboffice.modules.presentation.tools.spelling import PresentationSpellChecker
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def settings():
    s = AppSettings.get_instance()
    keep_limit = s.get_value("general/recent_files_limit", 20)
    keep_follow = s.get_value("view/pane_follows_selection", True)
    s.set_value(LECTERN_OPTIONS_KEY, {})
    yield s
    s.set_value(LECTERN_OPTIONS_KEY, {})
    s.set_value("general/recent_files_limit", keep_limit)
    s.set_value("view/pane_follows_selection", keep_follow)
    WindowManager.get_instance().recent_files.set_max_items(int(keep_limit))


def _close(win: LecternWindow) -> None:
    win.set_modified(False)
    win.close()


def _deck(n: int = 2) -> Presentation:
    pres = Presentation.create_new()
    while len(pres.slides) < n:
        pres.add_slide("text")
    return pres


def test_end_with_black_slide_off_ends_the_show(qapp, settings):
    settings.set_value(LECTERN_OPTIONS_KEY, {"end_black_slide": False})
    show = SlideShowView(_deck(1))
    show.next_slide()
    assert show.is_active is False


def test_end_with_black_slide_on_shows_end_screen(qapp, settings):
    show = SlideShowView(_deck(1))
    show.next_slide()
    assert show.is_ended is True and show.is_active is True
    show.end_show(prompt_ink=False)


def test_right_click_without_popup_menu_goes_back(qapp, settings, monkeypatch):
    settings.set_value(LECTERN_OPTIONS_KEY, {"popup_menu_click": False, "popup_menu_button": False})
    show = SlideShowView(_deck(2), start_slide_index=1)
    assert show.hud.btn_menu.isHidden()
    monkeypatch.setattr(show, "create_context_menu", lambda: pytest.fail("no menu expected"))
    show.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(5, 5)))
    show.finish_transition_now()
    assert show.current_slide_index == 0
    show.end_show(prompt_ink=False)


def _editor_on_new_textbox(win: LecternWindow):
    ws = win.presentation_view.workspace
    shape = Shape(id="tb", type="text", geom="rect", x=50, y=50, w=400, h=80)
    shape.text = TextBody.from_plain_text("")
    item = win.add_shape(shape)
    editor = item.start_text_editing()
    ws.canvas_view.setFocus()
    editor.setFocus()
    return editor


def _typed(win: LecternWindow, editor, text: str) -> str:
    view = win.presentation_view.workspace.canvas_view
    for ch in text:
        QTest.keyClick(view.viewport(), ch)
    return editor.toPlainText()


def test_smart_quotes_autocorrect_and_capitals_apply(qapp, settings):
    win = LecternWindow()
    win.show()
    editor = _editor_on_new_textbox(win)
    assert _typed(win, editor, 'teh "x" ') == "The “x” "
    _close(win)


def test_text_options_off_leave_typing_alone(qapp, settings):
    settings.set_value(
        LECTERN_OPTIONS_KEY,
        {"smart_quotes": False, "autocorrect": False, "cap_sentence": False},
    )
    win = LecternWindow()
    win.show()
    editor = _editor_on_new_textbox(win)
    assert _typed(win, editor, 'teh "x" ') == 'teh "x" '
    _close(win)


def test_recent_count_and_pane_follows_are_applied(qapp, settings, monkeypatch):
    win = LecternWindow()

    def accept(dlg):
        dlg.spin_recent.setValue(7)
        dlg.chk_pane_follows.setChecked(False)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(LecternOptionsDialog, "exec", accept)
    win.open_options_dialog()
    assert settings.get_value("general/recent_files_limit", 20) == 7
    assert WindowManager.get_instance().recent_files.max_items == 7
    assert bool(settings.get_value("view/pane_follows_selection", True)) is False
    _close(win)


def test_max_undos_applies_to_new_history_and_at_startup(qapp, settings, monkeypatch):
    win = LecternWindow()
    win.history.note_edit("canvas")
    win.presentation.slides[0].notes = "changed"
    win.history.flush()
    assert win.history.service.stack.count() == 1

    def accept(dlg):
        dlg.spin_max_undos.setValue(5)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(LecternOptionsDialog, "exec", accept)
    win.open_options_dialog()
    win.history.reset()
    assert win.history.service.stack.undoLimit() == 5
    _close(win)
    second = LecternWindow()
    assert second.history.service.stack.undoLimit() == 5
    _close(second)


def test_status_bar_option_reapplies_at_startup(qapp, settings):
    settings.set_value(LECTERN_OPTIONS_KEY, {"status_bar": False})
    win = LecternWindow()
    win.show()
    assert win.statusBar().isHidden()
    _close(win)


def test_startup_pane_option_shows_task_pane(qapp, settings):
    settings.set_value(LECTERN_OPTIONS_KEY, {"startup_pane": True})
    win = LecternWindow()
    win.show()
    assert win.task_pane_dock.isVisible()
    _close(win)


def test_new_slide_shows_layout_pane_only_when_enabled(qapp, settings):
    win = LecternWindow()
    win.show()
    win.task_pane_dock.hide()
    win.add_new_slide()
    assert win.task_pane_dock.isVisible()
    _close(win)
    settings.set_value(LECTERN_OPTIONS_KEY, {"layout_pane_on_new": False})
    win = LecternWindow()
    win.show()
    win.task_pane_dock.hide()
    win.add_new_slide()
    assert not win.task_pane_dock.isVisible()
    _close(win)


class _Engine:
    def is_valid_word(self, word: str) -> bool:
        return word.lower() in {"hello"}


def _spell_deck(text: str) -> Presentation:
    pres = _deck(1)
    shape = pres.slides[0].shapes[0]
    shape.text = TextBody.from_plain_text(text)
    return pres


def test_spelling_honours_ignore_uppercase_and_numbers(qapp):
    words = lambda chk: [i.word for i in iter(chk.next_issue, None) if not chk.ignore(i)]  # noqa: E731
    pres = _spell_deck("hello NASA abc123")
    default = PresentationSpellChecker(pres, _Engine())
    assert words(default) == ["abc123"]
    strict = PresentationSpellChecker(pres, _Engine(), ignore_uppercase=False, ignore_numbers=True)
    assert words(strict) == ["NASA"]


def test_dialog_has_no_spell_as_you_type_control(qapp):
    dlg = LecternOptionsDialog()
    assert not hasattr(dlg, "chk_check_spelling")
    assert "check_spelling" not in dlg.get_options()


def test_right_click_menu_shown_by_default(qapp, settings, monkeypatch):
    show = SlideShowView(_deck(2))
    shown: list[bool] = []

    class _Menu:
        def exec_(self, *_a):
            shown.append(True)

    monkeypatch.setattr(show, "create_context_menu", lambda: _Menu())
    show.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(5, 5)))
    assert shown == [True]
    assert not show.hud.btn_menu.isHidden()
    show.end_show(prompt_ink=False)


_ = Qt
