# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shell shortcuts, command search, ribbon honesty and menu i18n (issue #510)."""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest
from PySide6.QtGui import QAction, QShortcut
from PySide6.QtWidgets import QMessageBox, QWidget

from atboffice.core.i18n import load_locale
from atboffice.ui.dialogs.about_dialog import AboutDialog
from atboffice.ui.shell.base_window import BaseOfficeWindow
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.ui.shell.start_center import StartCenterWindow

EDITORS = [QuireWindow, LedgerWindow, LecternWindow]


def _new(cls: type, qtbot) -> Any:
    win = cls()
    qtbot.addWidget(win)
    win.show()
    return win


def _active_shortcuts(win: Any) -> Counter[str]:
    """Key sequences that would fire in ``win`` (enabled+visible actions, live QShortcuts)."""
    keys: Counter[str] = Counter()
    seen: set[int] = set()
    for action in win.findChildren(QAction):
        if id(action) in seen or not action.isEnabled() or not action.isVisible():
            continue
        seen.add(id(action))
        for seq in action.shortcuts():
            if not seq.isEmpty():
                keys[seq.toString()] += 1
    for sc in win.findChildren(QShortcut):
        parent = sc.parent()
        visible = isinstance(parent, QWidget) and parent.isVisible()
        if sc.isEnabled() and not sc.key().isEmpty() and visible:
            keys[sc.key().toString()] += 1
    return keys


@pytest.mark.parametrize("cls", EDITORS)
def test_ctrl_f1_is_bound_once_in_classic_and_ribbon_modes(qtbot, cls) -> None:
    win = _new(cls, qtbot)
    assert _active_shortcuts(win)["Ctrl+F1"] <= 1
    win.apply_theme(win.current_theme, "ribbon")
    win._sync_theme_chrome(win.current_theme, "ribbon")
    assert _active_shortcuts(win)["Ctrl+F1"] == 1
    win.apply_theme(win.current_theme, "classic")
    win._sync_theme_chrome(win.current_theme, "classic")
    assert win.action_registry.get_action("taskPane").shortcut().toString() == "Ctrl+F1"
    win.set_modified(False)


@pytest.mark.parametrize("cls", EDITORS)
def test_command_search_offers_only_visible_handled_actions(qtbot, cls) -> None:
    win = _new(cls, qtbot)
    box = win.init_command_search_box()
    reg = win.action_registry
    for query in ("slide", "sheet", "幻灯片", "工作表", "table", "zoom"):
        for res in box.search_commands(query):
            spec = reg.get_spec(res.action_id)
            action = reg.get_action(res.action_id)
            assert spec is not None and spec.handler is not None, res.action_id
            assert action is not None and action.isVisible(), res.action_id
    box.line_edit.setText("save")
    box.icon_btn.click()
    assert box.popup.isVisible()
    win.set_modified(False)


@pytest.mark.parametrize("cls", EDITORS)
def test_ribbon_hides_buttons_without_a_visible_action(qtbot, cls) -> None:
    win = _new(cls, qtbot)
    win.apply_theme(win.current_theme, "ribbon")
    win._sync_theme_chrome(win.current_theme, "ribbon")
    ribbon = win.ribbon_bar
    assert ribbon is not None
    from atboffice.ui.components.ribbon_bar import RibbonGroupWidget

    bound = [b for g in ribbon.findChildren(RibbonGroupWidget) for b in g._bound_buttons]
    assert bound
    for btn, action, item, _icon in bound:
        if not item.cmd or item.drop or item.menu_builder is not None:
            continue
        if action is None or not action.isVisible():
            assert btn.isHidden(), item.cmd
    win.set_modified(False)


def test_bring_all_to_front_raises_every_window(qtbot, monkeypatch) -> None:
    from atboffice.core.window_manager import WindowManager

    wm = WindowManager.get_instance()
    first, second = _new(QuireWindow, qtbot), _new(LedgerWindow, qtbot)
    for w in (first, second):
        wm.register_window(w)
    raised: list[Any] = []
    for w in (first, second):
        monkeypatch.setattr(w, "raise_", lambda w=w: raised.append(w))
    second.action_registry.get_action("window_bring_all").trigger()
    assert first in raised and second in raised and raised[-1] is second
    for w in (first, second):
        w.set_modified(False)
        wm.unregister_window(w) if hasattr(wm, "unregister_window") else None


def test_menus_translate_on_every_language_switch(qtbot) -> None:
    win = _new(QuireWindow, qtbot)
    action = win.action_registry.get_action("export_pdf")
    try:
        load_locale("en")
        assert "Export as PDF" in action.text().replace("&", "")
        load_locale("ja")
        assert "エクスポート" in action.text()
        load_locale("zh-CN")
        assert "导出为 PDF" in action.text()
        assert win.action_registry.get_spec("export_pdf").label == "导出为 PDF(&D)..."
    finally:
        load_locale("zh-CN")
    win.set_modified(False)


def test_quire_drawing_context_pane_commands_exist(qtbot) -> None:
    win = _new(QuireWindow, qtbot)
    for aid in ("draw_rotate_right", "draw_align_left"):
        action = win.action_registry.get_action(aid)
        assert action is not None and win.action_registry.get_spec(aid).handler is not None
    win.set_modified(False)


@pytest.mark.parametrize(
    "cls",
    [BaseOfficeWindow, StartCenterWindow, QuireWindow, LedgerWindow, LecternWindow],
)
def test_help_about_opens_about_dialog(qtbot, monkeypatch, cls) -> None:
    opened: list[AboutDialog] = []

    def fake_exec(self: AboutDialog) -> int:
        opened.append(self)
        return 0

    def fail_qmessagebox_about(*args: Any, **kwargs: Any) -> None:
        pytest.fail("QMessageBox.about should not be called")

    monkeypatch.setattr(AboutDialog, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "about", fail_qmessagebox_about)

    win = cls()
    qtbot.addWidget(win)
    assert type(win).show_about is BaseOfficeWindow.show_about

    if hasattr(win, "menu_bar"):
        win.menu_bar.action_map["help_about"].trigger()
    else:
        win.show_about()

    assert len(opened) == 1
    assert opened[0].parent() is win
    if hasattr(win, "set_modified"):
        win.set_modified(False)
