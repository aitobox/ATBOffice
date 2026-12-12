# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #560: theme tokens in dialogs, theme sync, per-app save format, error strings."""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMessageBox

from atboffice.core.i18n import get_i18n_manager
from atboffice.core.settings import (
    DEFAULT_SETTINGS,
    SAVE_FORMAT_CHOICES,
    get_app_settings,
    save_format_key,
)
from atboffice.core.window_manager import WindowManager
from atboffice.ui.shell import base_window
from atboffice.ui.shell.base_window import BaseOfficeWindow
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.ui.styles.luna_2003 import apply_theme_globally, read_saved_theme_and_style

SRC = Path(__file__).resolve().parents[2] / "src" / "atboffice"


@pytest.fixture(autouse=True)
def _reset_state():
    WindowManager.reset_instance()
    manager = get_i18n_manager()
    previous_locale = manager.current_locale
    previous_theme = read_saved_theme_and_style(get_app_settings())
    yield
    manager.set_locale(previous_locale)
    wm = WindowManager.get_instance()
    for w in list(wm.active_windows):
        w.set_modified(False)
        w.close()
    WindowManager.reset_instance()
    apply_theme_globally(*previous_theme)
    settings = get_app_settings()
    for app_type in SAVE_FORMAT_CHOICES:
        settings.set_value(save_format_key(app_type), DEFAULT_SETTINGS[save_format_key(app_type)])


# X8: each editor suggests its own default save format ---------------------------------


@pytest.mark.parametrize(
    ("cls", "ext"), [(QuireWindow, ".docx"), (LedgerWindow, ".xlsx"), (LecternWindow, ".pptx")]
)
def test_each_editor_suggests_its_own_save_extension(qtbot, cls, ext):
    win = cls()
    qtbot.addWidget(win)
    assert win._default_save_target_path().endswith(ext)


def test_per_app_save_format_setting_is_used(qtbot):
    get_app_settings().set_value("save/default_format_ledger", "csv")
    win = LedgerWindow()
    qtbot.addWidget(win)
    assert win._default_save_target_path().endswith(".csv")


def test_options_dialog_sets_a_save_format_per_editor(qtbot):
    from atboffice.ui.dialogs.options_dialog import OptionsDialog

    dlg = OptionsDialog()
    qtbot.addWidget(dlg)
    combos = dlg.combo_save_formats
    assert set(combos) == {"quire", "ledger", "lectern"}
    assert combos["quire"].currentText() == "docx"
    assert combos["ledger"].currentText() == "xlsx"
    assert combos["lectern"].currentText() == "pptx"
    combos["lectern"].setCurrentIndex(combos["lectern"].findText("ppsx"))
    dlg._on_ok()
    assert get_app_settings().get_value("save/default_format_lectern") == "ppsx"


# X9: a theme change reaches every window's menus -------------------------------------


def test_theme_change_updates_menus_in_every_window(qtbot):
    first = QuireWindow()
    second = LedgerWindow()
    qtbot.addWidget(first)
    qtbot.addWidget(second)
    WindowManager.get_instance().active_windows.update({first, second})

    first.set_color_theme("olive")
    assert second.current_theme == "olive"
    assert second.menu_bar.action_map["theme_luna_olive"].isChecked()
    assert not second.menu_bar.action_map["theme_apple"].isChecked()

    second.set_ui_style("paper")
    assert first.current_style == "paper"
    assert first.menu_bar.action_map["theme_style_paper"].isChecked()


# X10: user-facing open errors -----------------------------------------------------------


def _capture(monkeypatch) -> list[tuple[str, str]]:
    seen: list[tuple[str, str]] = []
    for level in ("critical", "warning", "information"):
        monkeypatch.setattr(
            QMessageBox, level, lambda _p, title, text, *a, **k: seen.append((title, text))
        )
    return seen


@pytest.mark.parametrize(("locale", "title"), [("zh-CN", "打开失败"), ("en", "Open Failed")])
def test_unreadable_file_error_is_translated(qtbot, monkeypatch, tmp_path, locale, title):
    get_i18n_manager().set_locale(locale)
    seen = _capture(monkeypatch)
    win = BaseOfficeWindow()
    qtbot.addWidget(win)
    win._show_unreadable_file_error(tmp_path / "broken.docx")
    assert seen[0][0] == title
    assert "broken.docx" in seen[0][1]
    if locale == "zh-CN":
        assert "corrupt" not in seen[0][1]


def test_unreadable_file_error_uses_zh_cn_source_strings():
    import inspect

    source = inspect.getsource(BaseOfficeWindow._show_unreadable_file_error)
    assert 'safe_tr("打开失败")' in source
    assert "Open Failed" not in source


def test_corpus_message_needs_a_developer_checkout(qtbot, monkeypatch, tmp_path):
    get_i18n_manager().set_locale("zh-CN")
    monkeypatch.setattr(base_window, "is_developer_checkout", lambda: False)
    link = tmp_path / "sample.docx"
    os.symlink("../../../.cache/atboffice_corpora/libreoffice/sample.docx", link)
    seen = _capture(monkeypatch)
    win = BaseOfficeWindow()
    qtbot.addWidget(win)

    assert win.open_file(link) is False
    assert win.last_open_failure == "missing"
    assert all("fetch_corpora" not in text for _title, text in seen)


# X12: dialogs and panes take colours from the theme -----------------------------------

THEMED_FILES = [
    "ui/dialogs/about_dialog.py",
    "ui/dialogs/update_dialog.py",
    "ui/dialogs/license_dialog.py",
    "ui/dialogs/options_dialog.py",
    "ui/dialogs/theme_dialog.py",
    "ui/dialogs/templates_dialog.py",
    "ui/dialogs/in_app_save_as_dialog.py",
    "ui/shell/start_center.py",
    "modules/presentation/views/workspace.py",
    "modules/spreadsheet/views/filter_dropdown.py",
    "modules/spreadsheet/views/editor_controller.py",
]
HEX = re.compile(r"#[0-9A-Fa-f]{3}(?:[0-9A-Fa-f]{3})?\b")
FONT_FAMILY = re.compile(r"font-family", re.IGNORECASE)


def _style_literals(path: Path) -> list[tuple[int, str]]:
    """String literals that style widgets, skipping colours handed to QColor for painting.

    Painted previews (the theme picker's page mock-ups, data highlight colours) draw
    content, not chrome, so only strings outside ``QColor(...)`` are checked.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    painted: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "QColor":
            painted.update(id(a) for a in ast.walk(node))
    found = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in painted
        ):
            found.append((node.lineno, node.value))
    return found


@pytest.mark.parametrize("rel", THEMED_FILES)
def test_dialog_styles_use_theme_tokens(rel):
    bad = [
        f"{rel}:{line}: {text.strip()[:60]!r}"
        for line, text in _style_literals(SRC / rel)
        if HEX.search(text) or FONT_FAMILY.search(text)
    ]
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("rel", THEMED_FILES)
def test_dialog_fonts_are_not_hard_coded(rel):
    source = (SRC / rel).read_text(encoding="utf-8")
    assert not re.search(r"QFont\(\s*[\"']", source), rel


def test_dialog_colours_follow_the_theme(qtbot):
    from atboffice.ui.dialogs.about_dialog import AboutDialog
    from atboffice.ui.styles.luna_2003 import ui_colors

    apply_theme_globally("blue", "classic")
    dlg = AboutDialog()
    qtbot.addWidget(dlg)
    assert ui_colors("blue").text.lower() in dlg.lbl_apps.styleSheet().lower()
