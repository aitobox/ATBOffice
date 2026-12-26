# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Options preferences dialog, AppSettings, and ThemeDialog."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import QSettings

from atboffice.core.i18n import SYSTEM_LOCALE_OPTION, get_i18n_manager, load_locale
from atboffice.core.settings import DEFAULT_SETTINGS, AppSettings, get_app_settings
from atboffice.core.window_manager import WindowManager
from atboffice.ui.dialogs.options_dialog import OptionsDialog
from atboffice.ui.dialogs.theme_dialog import SuiteThemeDialog, ThemeDialog, ThemesDialog
from atboffice.ui.shell.base_window import BaseOfficeWindow
from atboffice.ui.shell.mac_menu import MacMenuBar
from atboffice.ui.shell.start_center import StartCenterWindow
from atboffice.ui.styles.luna_2003 import (
    apply_theme_globally,
    get_luna_stylesheet,
)


@pytest.fixture(autouse=True)
def clean_settings_and_locale(tmp_path: Path):
    """Ensure each test runs with a clean isolated QSettings scope and default locale."""
    # Use temporary file format / organization for testing
    org_name = "ATBOfficeTest"
    app_name = "ATBOfficeTestApp"
    AppSettings._instance = AppSettings(org_name, app_name)
    app_settings = AppSettings.get_instance()
    app_settings.reset_defaults()

    load_locale("zh-CN")

    yield app_settings

    # Cleanup
    qset = QSettings(org_name, app_name)
    qset.clear()
    qset.sync()
    AppSettings.reset_instance()
    load_locale("zh-CN")


def test_app_settings_get_set_defaults_and_reset(clean_settings_and_locale):
    """Verify AppSettings typed access, defaults fallback, and full reset."""
    settings = clean_settings_and_locale

    # Check defaults
    assert settings.get_value("general/recent_files_limit") == 20
    assert settings.get_value("save/auto_save_interval") == 10
    assert settings.get_value("view/ui_scale") == "100%"
    assert settings.get_value("edit/default_font_size") == 14
    assert settings.get_default_font() == ("Tahoma", 14)
    assert settings.get_value("theme/active_theme") == "apple"
    assert settings.get_value("theme/ui_style") == "classic"
    assert settings.get_value("edit/show_gridlines") is True
    assert settings.get_value("locale/language") == SYSTEM_LOCALE_OPTION

    # Mutate values
    settings.set_value("general/recent_files_limit", 35)
    settings.set_value("save/auto_save_interval", 25)
    settings.set_value("edit/default_font_size", 18)
    settings.set_value("theme/active_theme", "silver")
    settings.set_value("edit/show_gridlines", False)
    settings.set_value("locale/language", "en")

    assert settings.get_value("general/recent_files_limit") == 35
    assert settings.get_value("save/auto_save_interval") == 25
    assert settings.get_value("edit/default_font_size") == 18
    assert settings.get_default_font() == ("Tahoma", 18)
    assert settings.get_value("theme/active_theme") == "silver"
    assert settings.get_value("edit/show_gridlines") is False
    assert settings.get_value("locale/language") == "en"

    # Reset
    settings.reset_defaults()
    assert settings.get_value("general/recent_files_limit") == 20
    assert settings.get_value("save/auto_save_interval") == 10
    assert settings.get_value("view/ui_scale") == "100%"
    assert settings.get_value("edit/default_font_size") == 14
    assert settings.get_default_font() == ("Tahoma", 14)
    assert settings.get_value("theme/active_theme") == "apple"
    assert settings.get_value("theme/ui_style") == "classic"
    assert settings.get_value("edit/show_gridlines") is True
    assert settings.get_value("locale/language") == SYSTEM_LOCALE_OPTION


def test_options_dialog_init_and_tabs(qapp):
    """Verify OptionsDialog initializes with all 6 tabs and expected control states."""
    dialog = OptionsDialog()
    assert dialog.tab_widget.count() == 6
    assert dialog.tab_widget.tabText(0) in ("常规", "General")
    assert dialog.tab_widget.tabText(1) in ("视图", "View")
    assert dialog.tab_widget.tabText(2) in ("编辑", "Edit")
    assert dialog.tab_widget.tabText(3) in ("保存", "Save")
    assert dialog.tab_widget.tabText(4) in ("语言", "Language")
    assert dialog.tab_widget.tabText(5) == "MCP"

    assert dialog.spin_recent_limit.value() == 20
    assert dialog.spin_auto_save.value() == 10
    assert dialog.combo_ui_scale.currentText() == "100%"
    assert dialog.spin_font_size.value() == 14
    assert dialog.rb_start_center.isChecked()
    assert dialog.chk_show_gridlines.isChecked()
    assert dialog.combo_language.itemData(0) == SYSTEM_LOCALE_OPTION
    assert dialog.combo_language.currentData() == SYSTEM_LOCALE_OPTION


def test_options_dialog_modify_and_save_persistence(qapp):
    """Verify modifying fields in OptionsDialog updates AppSettings and WindowManager."""
    dialog = OptionsDialog()

    # Modify values
    dialog.spin_recent_limit.setValue(45)
    dialog.spin_auto_save.setValue(18)
    dialog.txt_default_path.setText("/tmp/test_workspace")
    dialog.rb_start_new_doc.setChecked(True)
    dialog.chk_show_gridlines.setChecked(False)

    dialog.save_to_settings()

    settings = get_app_settings()
    assert settings.get_value("general/recent_files_limit") == 45
    assert settings.get_value("save/auto_save_interval") == 18
    assert settings.get_value("general/default_open_path") == "/tmp/test_workspace"
    assert settings.get_value("general/start_behavior") == "new_doc"
    assert settings.get_value("edit/show_gridlines") is False

    # Check WindowManager recent files limit sync
    wm = WindowManager.get_instance()
    assert wm.recent_files.max_items == 45


def test_options_dialog_restore_defaults(qapp):
    """Verify Restore Defaults button resets dialog controls to defaults."""
    dialog = OptionsDialog()
    dialog.spin_recent_limit.setValue(99)
    dialog.spin_auto_save.setValue(59)
    dialog.rb_start_new_doc.setChecked(True)
    idx_en = dialog.combo_language.findData("en")
    assert idx_en >= 0
    dialog.combo_language.setCurrentIndex(idx_en)

    dialog._on_restore_defaults()

    assert dialog.spin_recent_limit.value() == DEFAULT_SETTINGS["general/recent_files_limit"]
    assert dialog.spin_auto_save.value() == DEFAULT_SETTINGS["save/auto_save_interval"]
    assert dialog.rb_start_center.isChecked()
    assert dialog.combo_language.currentData() == SYSTEM_LOCALE_OPTION


def test_options_dialog_language_change_triggers_retranslate(qapp):
    """Verify switching language dynamically triggers retranslation across application."""
    dialog = OptionsDialog()

    # Switch to English
    idx_en = -1
    for i in range(dialog.combo_language.count()):
        if dialog.combo_language.itemData(i) == "en":
            idx_en = i
            break
    assert idx_en >= 0
    dialog.combo_language.setCurrentIndex(idx_en)
    dialog.save_to_settings()

    assert get_i18n_manager().current_locale == "en"
    assert dialog.windowTitle() == "Options"
    assert dialog.tab_widget.tabText(0) == "General"

    # Switch back to zh-CN
    idx_zh = -1
    for i in range(dialog.combo_language.count()):
        if dialog.combo_language.itemData(i) == "zh-CN":
            idx_zh = i
            break
    assert idx_zh >= 0
    dialog.combo_language.setCurrentIndex(idx_zh)
    dialog.save_to_settings()

    assert get_i18n_manager().current_locale == "zh-CN"
    assert dialog.tab_widget.tabText(0) == "常规"


def test_options_dialog_follow_system_language_switch_and_retranslate(qapp, monkeypatch):
    """Verify choosing 'Follow system language' resolves OS locale and retranslates item 0."""
    import atboffice.core.i18n as i18n_mod

    monkeypatch.setattr(i18n_mod, "detect_system_locale", lambda: "ja")

    settings = get_app_settings()
    settings.set_value("locale/language", "zh-CN")
    dialog = OptionsDialog()

    idx_sys = dialog.combo_language.findData(SYSTEM_LOCALE_OPTION)
    assert idx_sys == 0
    dialog.combo_language.setCurrentIndex(idx_sys)
    dialog.save_to_settings()

    assert settings.get_value("locale/language") == SYSTEM_LOCALE_OPTION
    assert get_i18n_manager().current_locale == "ja"
    assert dialog.combo_language.itemText(0) == "システムの言語設定に従う"

    idx_en = dialog.combo_language.findData("en")
    assert idx_en >= 0
    dialog.combo_language.setCurrentIndex(idx_en)
    dialog.save_to_settings()

    assert get_i18n_manager().current_locale == "en"
    assert dialog.combo_language.itemText(0) == "Follow system language"


def test_apply_startup_settings_follows_system_locale_by_default(qapp, monkeypatch):
    """Verify startup settings follow system locale by default and honor explicit locales."""
    import atboffice.core.i18n as i18n_mod

    monkeypatch.setattr(i18n_mod, "detect_system_locale", lambda: "de")
    settings = get_app_settings()
    settings.reset_defaults()

    settings.apply_startup_settings()
    assert get_i18n_manager().current_locale == "de"

    settings.set_value("locale/language", "fr")
    settings.apply_startup_settings()
    assert get_i18n_manager().current_locale == "fr"


def test_theme_dialog_cards_and_selection(qtbot):
    """Verify ThemeDialog orthogonal color (6) and UI style (3) selection and revert."""
    theme_dialog = ThemeDialog()
    qtbot.addWidget(theme_dialog)
    assert len(theme_dialog.color_cards) == 6
    for key in ("apple", "blue", "silver", "olive", "classic", "paper"):
        assert key in theme_dialog.color_cards
    assert len(theme_dialog.style_cards) == 3
    for skey in ("classic", "paper", "ribbon"):
        assert skey in theme_dialog.style_cards

    # Select silver color while keeping classic style
    theme_dialog._on_color_selected("silver")
    assert theme_dialog.selected_theme == "silver"
    assert theme_dialog.selected_style == "classic"
    assert theme_dialog.color_cards["silver"].is_selected
    assert theme_dialog.style_cards["classic"].is_selected
    assert theme_dialog.style_cards["classic"].preview.color_theme == "silver"
    assert get_app_settings().get_value("theme/active_theme") == "silver"
    assert get_app_settings().get_value("theme/ui_style") == "classic"

    # Toggle live preview off reverts active theme until accepted
    theme_dialog.chk_live_preview.setChecked(False)
    assert get_app_settings().get_value("theme/active_theme") == "apple"
    theme_dialog.chk_live_preview.setChecked(True)
    assert get_app_settings().get_value("theme/active_theme") == "silver"

    # Combine Luna Blue + Ribbon and accept
    theme_dialog._on_color_selected("blue")
    theme_dialog._on_style_selected("ribbon")
    assert theme_dialog.selected_theme == "blue"
    assert theme_dialog.selected_style == "ribbon"
    assert theme_dialog.color_cards["blue"].is_selected
    assert theme_dialog.style_cards["ribbon"].is_selected
    theme_dialog._on_accept()
    settings = get_app_settings()
    assert settings.get_value("theme/active_theme") == "blue"
    assert settings.get_value("theme/ui_style") == "ribbon"

    # Reopening highlights blue + ribbon; switching to olive + paper and rejecting reverts both
    theme_dialog2 = ThemeDialog()
    qtbot.addWidget(theme_dialog2)
    assert theme_dialog2.selected_theme == "blue"
    assert theme_dialog2.selected_style == "ribbon"
    assert theme_dialog2.color_cards["blue"].is_selected
    assert theme_dialog2.style_cards["ribbon"].is_selected
    theme_dialog2._on_color_selected("olive")
    theme_dialog2._on_style_selected("paper")
    assert settings.get_value("theme/active_theme") == "olive"
    assert settings.get_value("theme/ui_style") == "paper"
    theme_dialog2._on_reject()
    assert settings.get_value("theme/active_theme") == "blue"
    assert settings.get_value("theme/ui_style") == "ribbon"

    # Closing via reject() directly also restores both dimensions
    theme_dialog3 = ThemeDialog()
    qtbot.addWidget(theme_dialog3)
    theme_dialog3._on_color_selected("paper")
    theme_dialog3._on_style_selected("classic")
    theme_dialog3.reject()
    assert settings.get_value("theme/active_theme") == "blue"
    assert settings.get_value("theme/ui_style") == "ribbon"

    apply_theme_globally("blue", style="classic")


def test_theme_dialog_retranslate_ui(qtbot):
    """Verify ThemeDialog handles dynamic language retranslation across both sections."""
    theme_dialog = ThemeDialog()
    qtbot.addWidget(theme_dialog)
    load_locale("en")
    theme_dialog.retranslate_ui()
    assert theme_dialog.windowTitle() == "Themes"
    assert theme_dialog.lbl_classic_section.text() == "Color Palette"
    assert theme_dialog.lbl_suite_section.text() == "UI Style and Layout"
    assert theme_dialog.color_cards["paper"].lbl_title.text() == "Warm Paper"
    assert theme_dialog.style_cards["paper"].lbl_title.text() == "Paper Modern Flat"
    assert theme_dialog.style_cards["ribbon"].lbl_title.text() == "Ribbon"

    load_locale("zh-CN")
    theme_dialog.retranslate_ui()
    assert theme_dialog.windowTitle() == "外观主题选择器"
    assert theme_dialog.lbl_classic_section.text() == "配色方案"
    assert theme_dialog.lbl_suite_section.text() == "界面样式与布局"
    assert theme_dialog.color_cards["paper"].lbl_title.text() == "暖纸青绿"
    assert theme_dialog.style_cards["paper"].lbl_title.text() == "Paper 现代扁平"
    assert theme_dialog.style_cards["ribbon"].lbl_title.text() == "Ribbon 功能区"


def test_all_theme_entry_points_open_unified_dialog(qtbot):
    """Verify Options, editor windows, and Start Center all open the unified ThemeDialog."""
    assert SuiteThemeDialog is ThemeDialog
    assert ThemesDialog is ThemeDialog

    opts = OptionsDialog()
    qtbot.addWidget(opts)
    base_win = BaseOfficeWindow()
    qtbot.addWidget(base_win)
    sc = StartCenterWindow()
    qtbot.addWidget(sc)

    with patch("atboffice.ui.dialogs.theme_dialog.ThemeDialog.exec", return_value=0) as mock_exec:
        opts._on_open_theme_dialog()
        base_win.show_theme_dialog()
        sc.show_theme_dialog()
        assert mock_exec.call_count == 3

    opts.close()
    base_win.close()
    sc.close()


def test_apply_theme_globally_and_hot_reload(qapp):
    """Verify apply_theme_globally updates window themes across all 4 themes."""
    win = BaseOfficeWindow()
    win.show()

    # Blue
    apply_theme_globally("blue")
    assert win.current_theme == "blue"

    # Silver
    apply_theme_globally("silver")
    assert win.current_theme == "silver"

    # Olive
    apply_theme_globally("olive")
    assert win.current_theme == "olive"

    # Classic
    apply_theme_globally("classic")
    assert win.current_theme == "classic"

    # Verify stylesheet generation for all 5 colors and classic vs paper styles
    for t in ("blue", "silver", "olive", "classic", "paper"):
        qss_classic = get_luna_stylesheet(t, "classic")
        qss_paper = get_luna_stylesheet(t, "paper")
        assert len(qss_classic) > 200
        assert "QMainWindow" in qss_classic
        assert "QToolBar" in qss_classic
        assert qss_classic != qss_paper

    win.close()
    apply_theme_globally("blue", style="classic")


def test_start_center_settings_button_wiring(qapp):
    """Verify clicking settings button in Start Center opens OptionsDialog."""
    sc = StartCenterWindow()
    sc.show()

    with patch("atboffice.ui.dialogs.options_dialog.OptionsDialog.exec") as mock_exec:
        sc.btn_settings.click()
        assert mock_exec.called

    sc.close()


def test_mac_menu_tools_options_and_theme_actions(qapp):
    """Verify macOS menu bar has tools_options and all theme action handlers connected."""
    win = BaseOfficeWindow()
    win.action_registry = None
    menu = MacMenuBar(win)

    assert "tools_options" in menu.action_map
    assert "theme_selector" in menu.action_map
    assert "theme_luna_blue" in menu.action_map
    assert "theme_luna_silver" in menu.action_map
    assert "theme_luna_olive" in menu.action_map
    assert "theme_classic" in menu.action_map
    assert "theme_paper" in menu.action_map
    assert "theme_style_classic" in menu.action_map
    assert "theme_style_paper" in menu.action_map
    assert "theme_style_ribbon" in menu.action_map

    # Test triggering tools_options
    with patch.object(win, "show_options_dialog") as mock_opts:
        menu.action_map["tools_options"].trigger()
        assert mock_opts.called

    # Test triggering theme_selector
    with patch.object(win, "show_theme_dialog") as mock_theme_dlg:
        menu.action_map["theme_selector"].trigger()
        assert mock_theme_dlg.called

    # Switching colors preserves active style; switching styles preserves active color
    menu.action_map["theme_style_paper"].trigger()
    assert win.current_style == "paper"

    menu.action_map["theme_luna_olive"].trigger()
    assert win.current_theme == "olive"
    assert win.current_style == "paper"

    menu.action_map["theme_classic"].trigger()
    assert win.current_theme == "classic"
    assert win.current_style == "paper"

    menu.action_map["theme_paper"].trigger()
    assert win.current_theme == "paper"
    assert win.current_style == "paper"

    menu.action_map["theme_style_ribbon"].trigger()
    assert win.current_theme == "paper"
    assert win.current_style == "ribbon"

    win.close()
    apply_theme_globally("blue", style="classic")


def test_options_dialog_wires_all_global_settings(qtbot, tmp_path, monkeypatch):
    """Verify all OptionsDialog settings are read and applied cleanly without stubs."""
    from pathlib import Path

    from PySide6.QtWidgets import QFileDialog

    from atboffice.core.settings import DEFAULT_SETTINGS, get_app_settings
    from atboffice.ui.shell.lectern_window import LecternWindow
    from atboffice.ui.shell.ledger_window import LedgerWindow
    from atboffice.ui.shell.quire_window import QuireWindow
    from atboffice.ui.styles.luna_2003 import ui_font
    from atboffice.utils.font_registry import scan_system_fonts

    settings = get_app_settings()
    assert "spelling/check_grammar_as_you_type" not in DEFAULT_SETTINGS
    custom_dir = tmp_path / "docs_home"
    custom_dir.mkdir()

    try:
        dlg = OptionsDialog()
        qtbot.addWidget(dlg)

        # Each editor's save format dropdown lists only formats that editor can write
        for app_type, combo in dlg.combo_save_formats.items():
            formats = [combo.itemText(i) for i in range(combo.count())]
            assert formats[0] == {"quire": "docx", "ledger": "xlsx", "lectern": "pptx"}[app_type]
            assert "odt" not in formats

        dlg.txt_default_path.setText(str(custom_dir))
        dlg.combo_ui_scale.setCurrentText("125%")
        dlg.spin_status_timeout.setValue(4500)
        dlg.combo_font_family.setCurrentText("Arial")
        dlg.spin_font_size.setValue(16)
        dlg.chk_show_gridlines.setChecked(False)
        dlg.chk_scan_system_fonts.setChecked(False)
        dlg.spin_auto_save.setValue(5)
        dlg.combo_save_formats["quire"].setCurrentText("docx")
        dlg.save_to_settings()

        # 1. ui_scale scales ui_font()
        assert ui_font(12.0).pointSizeF() == 15.0

        # 2. fonts/scan_system_fonts skips full system scan when disabled unless forced
        limited = scan_system_fonts(force=False)
        full = scan_system_fonts(force=True)
        assert len(full) >= len(limited)

        # 3. default_open_path & status_bar_timeout & default_font & show_gridlines
        q_win = QuireWindow()
        l_win = LedgerWindow()
        p_win = LecternWindow()
        from atboffice.core.window_manager import WindowManager

        wm = WindowManager.get_instance()
        for w in (q_win, l_win, p_win):
            wm.register_window(w)
            qtbot.addWidget(w)

        assert q_win.writer_view.canvas_view.doc.styles["Normal"].r_pr.font == "Arial"
        assert q_win.writer_view.canvas_view.doc.styles["Normal"].r_pr.sz == 16.0
        assert l_win.spreadsheet_view.model.default_font_family == "Arial"
        assert l_win.spreadsheet_view.model.default_font_size == 16
        assert l_win.spreadsheet_view.model.view_state.show_grid_lines is False
        # Lectern: a new deck's body text uses the default face (#622).
        p_designs = p_win.presentation_view.presentation.designs.values()
        assert p_designs and all(d.fonts["minor"] == "Arial" for d in p_designs)

        seen_open_dirs: list[str] = []
        seen_save_targets: list[str] = []
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda _p, _cap, d, _flt: seen_open_dirs.append(d) or ("", ""),
        )
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda _p, _cap, d, _flt: seen_save_targets.append(d) or ("", ""),
        )
        q_win.open_file_dialog()
        q_win.save_file_as()
        assert seen_open_dirs == [str(custom_dir)]
        assert seen_save_targets and Path(seen_save_targets[0]).parent == custom_dir
        assert seen_save_targets[0].endswith(".docx")

        captured_timeouts: list[tuple[str, int]] = []
        monkeypatch.setattr(
            q_win.statusBar(),
            "showMessage",
            lambda msg, to=0: captured_timeouts.append((msg, to)),
        )
        q_win.show_status_message("ok")
        assert captured_timeouts == [("ok", 4500)]

        # 4. Live auto_save_interval update refreshes running RecoveryService timers
        dlg.spin_auto_save.setValue(3)
        dlg.save_to_settings()
        assert q_win.recovery_service._interval_ms == 3 * 60 * 1000
        assert l_win.recovery_service._interval_ms == 3 * 60 * 1000
        assert p_win.recovery_service._interval_ms == 3 * 60 * 1000

        for w in (q_win, l_win, p_win):
            w.set_modified(False)
            wm.unregister_window(w)
            w.close()
    finally:
        settings.reset_defaults()
        apply_theme_globally("blue", style="classic")


# -- Issue #683: the AI agent (MCP) opt-in -------------------------------------


class _ServerStub:
    """What the dialog's fakes share with the in-app server."""

    restricted: bool | None = None

    def add_status_listener(self, listener):
        return lambda: None

    def set_restrict_to_open_documents(self, restrict: bool) -> None:
        self.restricted = restrict


def test_the_agent_server_is_off_by_default(qtbot) -> None:
    """Nothing listens until the person says so."""
    assert DEFAULT_SETTINGS["mcp/enable_local_server"] is False

    dlg = OptionsDialog()
    qtbot.addWidget(dlg)

    assert dlg.chk_mcp_server.isChecked() is False
    assert dlg.spin_mcp_port.isEnabled() is False


def test_the_port_controls_follow_the_switch(qtbot) -> None:
    dlg = OptionsDialog()
    qtbot.addWidget(dlg)

    dlg.chk_mcp_server.setChecked(True)
    assert dlg.spin_mcp_port.isEnabled() is True
    assert dlg.btn_mcp_copy.isEnabled() is True

    dlg.chk_mcp_server.setChecked(False)
    assert dlg.spin_mcp_port.isEnabled() is False


def test_turning_the_server_on_starts_it(qtbot, monkeypatch) -> None:
    """Applying the switch starts the loopback server and stores the choice."""
    from atboffice.mcp import server as mcp_server

    calls: list[str] = []

    class FakeServer(_ServerStub):
        def __init__(self) -> None:
            self.port = 7345
            self.running = False

        def start(self):
            calls.append("start")
            self.running = True
            return mcp_server.LocalServerStatus(running=True, host="127.0.0.1", port=self.port)

        def stop(self) -> None:
            calls.append("stop")
            self.running = False

        def status(self):
            return mcp_server.LocalServerStatus(
                running=self.running,
                host="127.0.0.1" if self.running else "",
                port=self.port if self.running else 0,
            )

    fake = FakeServer()
    monkeypatch.setattr(mcp_server, "get_local_server", lambda **kwargs: fake)
    monkeypatch.setattr(mcp_server, "mcp_available", lambda: True)

    dlg = OptionsDialog()
    qtbot.addWidget(dlg)
    dlg.chk_mcp_server.setChecked(True)
    dlg.spin_mcp_port.setValue(7399)
    dlg.save_to_settings()

    assert "start" in calls
    assert bool(dlg.settings.get_value("mcp/enable_local_server", False)) is True
    assert int(dlg.settings.get_value("mcp/port", 0)) == 7399


def test_turning_the_server_off_stops_it(qtbot, monkeypatch) -> None:
    from atboffice.mcp import server as mcp_server

    calls: list[str] = []

    class RunningServer(_ServerStub):
        port = 7345
        running = True

        def stop(self) -> None:
            calls.append("stop")
            self.running = False

        def start(self):  # pragma: no cover - must not be reached
            calls.append("start")
            return self.status()

        def status(self):
            return mcp_server.LocalServerStatus(running=self.running)

    monkeypatch.setattr(mcp_server, "get_local_server", lambda **kwargs: RunningServer())
    monkeypatch.setattr(mcp_server, "mcp_available", lambda: True)

    get_app_settings().set_value("mcp/enable_local_server", True)
    dlg = OptionsDialog()
    qtbot.addWidget(dlg)
    dlg.save_to_settings()
    assert calls == [], "OK on some other option must leave a running server alone"

    dlg.chk_mcp_server.setChecked(False)
    dlg.save_to_settings()

    assert calls == ["stop"]


def test_a_missing_sdk_is_explained_not_hidden(qtbot, monkeypatch) -> None:
    """Without the optional extra the switch says what to install."""
    from atboffice.mcp import server as mcp_server

    monkeypatch.setattr(mcp_server, "mcp_available", lambda: False)

    dlg = OptionsDialog()
    qtbot.addWidget(dlg)

    assert dlg.chk_mcp_server.isEnabled() is False
    assert "atboffice[mcp]" in dlg.lbl_mcp_status.text()


def test_restore_defaults_turns_the_server_off(qtbot) -> None:
    dlg = OptionsDialog()
    qtbot.addWidget(dlg)
    dlg.chk_mcp_server.setChecked(True)

    dlg._on_restore_defaults()

    assert dlg.chk_mcp_server.isChecked() is False
    assert dlg.spin_mcp_port.value() == int(DEFAULT_SETTINGS["mcp/port"])


def test_the_agent_group_follows_a_language_change(qtbot, monkeypatch) -> None:
    """Rule 1: every visible string is retranslated, the agent group included."""
    from atboffice.ui.dialogs import options_dialog as module

    dlg = OptionsDialog()
    qtbot.addWidget(dlg)

    monkeypatch.setattr(module, "safe_tr", lambda text, *args: f"<{text}>")
    dlg.retranslate_ui()

    assert dlg.grp_agent.title() == "<AI 助手（MCP）>"
    assert dlg.chk_mcp_server.text() == "<允许 AI 助手在本机编辑打开的文档>"
    assert dlg.lbl_mcp_port.text() == "<端口：>"
    assert dlg.btn_mcp_copy.text() == "<复制连接信息>"
