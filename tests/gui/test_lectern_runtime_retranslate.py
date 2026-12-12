# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#617: Lectern toolbars, view buttons and dialogs switch language at runtime."""

from __future__ import annotations

import pytest

from atboffice.core.i18n import load_locale
from atboffice.ui.shell.lectern_commands import TableBordersShadingDialog
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def zh_after():
    load_locale("zh-CN")
    yield
    load_locale("zh-CN")


def _has_cjk(text: str) -> bool:
    return any("一" <= ch <= "鿿" for ch in text)


def test_toolbar_action_switches_language_both_ways(qapp, zh_after):
    # Built in Japanese, the toolbar actions must still switch to English and Chinese.
    load_locale("ja")
    win = LecternWindow()
    # Registered by the toolbar builders (not by the menus).
    preview = win.action_registry.get_action("playAnimation")
    select = win.action_registry.get_action("selectObjects")
    assert preview is not None and select is not None
    load_locale("en")
    win.retranslate_ui()
    assert preview.text() == "&Preview Animation"
    assert select.toolTip() == "Select drawing objects on the canvas"
    load_locale("zh-CN")
    win.retranslate_ui()
    assert preview.text() == "预览动画(&P)"
    assert select.toolTip() == "框选画布中的图形对象"
    load_locale("en")
    win.retranslate_ui()
    assert select.toolTip() == "Select drawing objects on the canvas"
    win.set_modified(False)
    win.close()


def test_view_button_tooltips_never_mix_languages(qapp, zh_after):
    win = LecternWindow()
    buttons = [win.btn_view_normal, win.btn_view_sorter, win.btn_view_notes, win.btn_view_show]
    win.retranslate_ui()
    assert [b.toolTip() for b in buttons] == ["普通视图", "幻灯片浏览视图", "备注页", "幻灯片放映"]
    load_locale("en")
    win.retranslate_ui()
    tips = [b.toolTip() for b in buttons]
    assert tips == ["Normal View", "Slide Sorter View", "Notes Page", "Slide Show"]
    assert not any(_has_cjk(t) for t in tips)
    win.set_modified(False)
    win.close()


def test_table_borders_dialog_retranslates(qapp, zh_after):
    dlg = TableBordersShadingDialog({"dash": "dash", "w": 2.0, "c": "#FF0000"})
    assert dlg.windowTitle() == "边框和底纹"
    assert dlg.cb_dash.currentData() == "dash"
    assert dlg.sp_weight.value() == 2.0
    load_locale("en")
    dlg.retranslate_ui()
    assert dlg.windowTitle() == "Borders and Shading"
    assert dlg.cb_mode.itemText(0) == "All Borders"
    assert dlg.lbl_mode.text() == "Borders:"
    assert not _has_cjk(dlg.cb_shade.itemText(1))
    dlg.close()
