# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for StartCenterWindow UI components, recent files, and drag-drop support."""

from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QMessageBox, QPushButton

from atboffice.core.recent_files import RecentFilesManager
from atboffice.core.window_manager import WindowManager
from atboffice.ui.shell.start_center import StartCenterWindow


@pytest.fixture(autouse=True)
def setup_test_env(tmp_path: Path):
    """Ensure clean WindowManager and RecentFilesManager state for each test."""
    WindowManager.reset_instance()
    storage = tmp_path / "test_recent.json"
    rf_mgr = RecentFilesManager(storage_path=storage)
    rf_mgr.clear_all()
    wm = WindowManager.get_instance()
    wm.recent_files = rf_mgr
    yield
    WindowManager.reset_instance()


def test_start_center_window_ui_init(qtbot):
    """Test initial UI setup and required widget attributes."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    assert win.acceptDrops() is True
    assert "Start Center" in win.windowTitle() or "启动中心" in win.windowTitle()
    assert isinstance(win.btn_new_quire, QPushButton)
    assert isinstance(win.btn_new_ledger, QPushButton)
    assert isinstance(win.btn_new_lectern, QPushButton)
    assert isinstance(win.btn_open_file, QPushButton)
    assert win.recent_list_widget is not None
    assert win.stacked_widget is not None


def test_start_center_drag_drop_accepts_urls(qtbot, tmp_path: Path):
    """Test dragEnterEvent accepts file URLs and ignores invalid mimes."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    sample_doc = tmp_path / "test.docx"
    sample_doc.touch()

    mime_data = QMimeData()
    mime_data.setUrls([QUrl.fromLocalFile(str(sample_doc))])

    event = QDragEnterEvent(
        QPoint(10, 10),
        Qt.DropAction.CopyAction,
        mime_data,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.dragEnterEvent(event)
    assert event.isAccepted()

    # Reject non-URL mime data
    text_mime = QMimeData()
    text_mime.setText("plain text")
    reject_event = QDragEnterEvent(
        QPoint(10, 10),
        Qt.DropAction.CopyAction,
        text_mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.dragEnterEvent(reject_event)
    assert not reject_event.isAccepted()


def test_start_center_drop_event_opens_file(qtbot, tmp_path: Path):
    """Test dropEvent parses URLs and routes to WindowManager.open_file_auto."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    sample_file = tmp_path / "sample.xlsx"
    sample_file.touch()

    mime_data = QMimeData()
    mime_data.setUrls([QUrl.fromLocalFile(str(sample_file))])

    event = QDropEvent(
        QPoint(10, 10),
        Qt.DropAction.CopyAction,
        mime_data,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )

    with patch.object(WindowManager.get_instance(), "open_file_auto") as mock_open:
        win.dropEvent(event)
        assert event.isAccepted()
        mock_open.assert_called_once_with(sample_file.resolve())


def test_start_center_navigation_toggle(qtbot):
    """Test switching between Recent Files and Templates view pages."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    assert win.stacked_widget.currentIndex() == 0  # Recent files default

    win.btn_nav_templates.click()
    assert win.stacked_widget.currentIndex() == 1

    win.btn_nav_recent.click()
    assert win.stacked_widget.currentIndex() == 0


def test_start_center_recent_files_listing_and_empty_state(qtbot, tmp_path: Path):
    """Test recent files list refresh and empty state visibility."""
    win = StartCenterWindow()
    qtbot.addWidget(win)
    win.show()

    wm = WindowManager.get_instance()
    wm.recent_files.clear_all()
    win.refresh_recent_files()

    assert win.recent_list_widget.count() == 0
    assert not win.empty_state_widget.isHidden()
    assert win.empty_state_widget.isVisible()
    assert not win.btn_clear_recent.isEnabled()

    # Add items
    file1 = tmp_path / "doc1.docx"
    file1.touch()
    wm.recent_files.add_file(file1, "quire")

    file2 = tmp_path / "sheet1.xlsx"
    file2.touch()
    wm.recent_files.add_file(file2, "ledger")

    win.refresh_recent_files()
    assert win.recent_list_widget.count() == 2
    assert win.empty_state_widget.isHidden()
    assert not win.empty_state_widget.isVisible()
    assert win.recent_list_widget.isVisible()
    assert win.btn_clear_recent.isEnabled()


def test_start_center_open_recent_item_existing(qtbot, tmp_path: Path):
    """Test activating an existing recent item opens the document."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    sample = tmp_path / "demo.docx"
    sample.touch()

    wm = WindowManager.get_instance()
    wm.recent_files.add_file(sample, "quire")
    win.refresh_recent_files()

    item = win.recent_list_widget.item(0)
    with patch.object(wm, "open_file_auto") as mock_open:
        win._on_recent_item_activated(item)
        mock_open.assert_called_once_with(sample.resolve())


def test_start_center_open_recent_item_missing_prompts_remove(qtbot, tmp_path: Path):
    """Test activating a missing file prompts user to remove it from history."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    missing = tmp_path / "deleted.docx"
    wm = WindowManager.get_instance()
    wm.recent_files.add_file(missing, "quire")
    win.refresh_recent_files()
    assert win.recent_list_widget.count() == 1

    item = win.recent_list_widget.item(0)

    # When user clicks Yes to remove
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
        win._on_recent_item_activated(item)
        assert win.recent_list_widget.count() == 0
        assert len(wm.recent_files.get_entries()) == 0


def test_start_center_clear_recent_files(qtbot, tmp_path: Path):
    """Test clearing all recent files with confirmation."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    wm = WindowManager.get_instance()
    f1 = tmp_path / "f1.docx"
    f1.touch()
    wm.recent_files.add_file(f1, "quire")
    win.refresh_recent_files()
    assert win.recent_list_widget.count() == 1

    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
        win.btn_clear_recent.click()
        assert win.recent_list_widget.count() == 0
        assert len(wm.recent_files.get_entries()) == 0


def test_start_center_quick_launch_buttons(qtbot):
    """Test quick launch buttons invoke WindowManager factory methods."""
    win = StartCenterWindow()
    qtbot.addWidget(win)
    wm = WindowManager.get_instance()

    with patch.object(wm, "open_quire") as mock_quire:
        win.btn_new_quire.click()
        mock_quire.assert_called_once()

    with patch.object(wm, "open_ledger") as mock_ledger:
        win.btn_new_ledger.click()
        mock_ledger.assert_called_once()

    with patch.object(wm, "open_lectern") as mock_lectern:
        win.btn_new_lectern.click()
        mock_lectern.assert_called_once()


def test_start_center_open_file_dialog_success(qtbot, tmp_path: Path):
    """Test clicking open file button opens document when file is chosen."""
    win = StartCenterWindow()
    qtbot.addWidget(win)
    sample_file = tmp_path / "budget.xlsx"
    sample_file.touch()

    wm = WindowManager.get_instance()
    with (
        patch(
            "atboffice.ui.shell.start_center.QFileDialog.getOpenFileName",
            return_value=(str(sample_file), "All Files (*)"),
        ),
        patch.object(wm, "open_file_auto") as mock_open,
    ):
        win.btn_open_file.click()
        mock_open.assert_called_once_with(sample_file.resolve())


def test_start_center_open_file_dialog_cancelled(qtbot):
    """Test clicking open file button does nothing when user cancels dialog."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    wm = WindowManager.get_instance()
    with (
        patch(
            "atboffice.ui.shell.start_center.QFileDialog.getOpenFileName",
            return_value=("", ""),
        ),
        patch.object(wm, "open_file_auto") as mock_open,
    ):
        win.btn_open_file.click()
        mock_open.assert_not_called()


def test_start_center_remove_single_item(qtbot, tmp_path: Path):
    """Test removing a specific item via row remove button."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    wm = WindowManager.get_instance()
    f1 = tmp_path / "item1.docx"
    f1.touch()
    f2 = tmp_path / "item2.xlsx"
    f2.touch()
    wm.recent_files.add_file(f1, "quire")
    wm.recent_files.add_file(f2, "ledger")
    win.refresh_recent_files()
    assert win.recent_list_widget.count() == 2

    # Remove f1
    win._remove_recent_item(f1.resolve())
    assert win.recent_list_widget.count() == 1
    remaining_paths = [e.path for e in wm.recent_files.get_entries()]
    assert f1.resolve() not in remaining_paths
    assert f2.resolve() in remaining_paths


def test_start_center_retranslate_ui(qtbot):
    """Test retranslate_ui updates localized labels, titles, and refreshes recents."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    with patch.object(win, "refresh_recent_files") as mock_refresh:
        win.retranslate_ui()
        mock_refresh.assert_called_once()

    assert "ATBOffice" in win.windowTitle()
    assert win.lbl_recent_title.text() != ""
    assert win.lbl_templates_title.text() != ""
    assert win.btn_clear_recent.text() != ""


def test_start_center_recent_item_activated_invoked_exactly_once(qtbot, tmp_path: Path):
    """Test activating a recent item emits itemActivated and opens document exactly once."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    sample = tmp_path / "single_open.docx"
    sample.touch()

    wm = WindowManager.get_instance()
    wm.recent_files.add_file(sample, "quire")
    win.refresh_recent_files()

    item = win.recent_list_widget.item(0)
    with patch.object(wm, "open_file_auto") as mock_open:
        win.recent_list_widget.itemActivated.emit(item)
        assert mock_open.call_count == 1


def test_start_center_template_card_mouse_press(qtbot):
    """Test TemplateCard triggers callback on LeftButton mouse press with QMouseEvent."""
    from unittest.mock import MagicMock

    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent

    from atboffice.ui.shell.start_center import TemplateCard

    mock_cb = MagicMock()
    card = TemplateCard("Test", "Subtitle", "📄", mock_cb)
    qtbot.addWidget(card)

    left_event = QMouseEvent(
        QMouseEvent.Type.MouseButtonPress,
        QPointF(10.0, 10.0),
        QPointF(10.0, 10.0),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    card.mousePressEvent(left_event)
    mock_cb.assert_called_once()


def test_start_center_settings_and_about(qtbot):
    """Test settings and about buttons triggers without error."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    with patch.object(win, "show_options_dialog") as mock_opts:
        win.btn_settings.click()
        mock_opts.assert_called_once()

    with patch.object(win, "show_about") as mock_about:
        win.btn_about.click()
        mock_about.assert_called_once()


def test_start_center_window_manager_show(qtbot):
    """Test WindowManager.show_start_center instantiates StartCenterWindow."""
    wm = WindowManager.get_instance()
    sc = wm.show_start_center()
    qtbot.addWidget(sc)

    assert isinstance(sc, StartCenterWindow)
    assert sc.isVisible()
    assert wm.start_center is sc


def test_options_dialog_system_fonts_and_ui_scale(qtbot):
    """Verify OptionsDialog system fonts scanning, UI scale, and persistence."""
    from PySide6.QtWidgets import QApplication

    from atboffice.core.settings import DEFAULT_SETTINGS, get_app_settings
    from atboffice.ui.dialogs.options_dialog import OptionsDialog
    from atboffice.ui.styles.luna_2003 import apply_application_look

    settings = get_app_settings()
    try:
        dlg = OptionsDialog()
        qtbot.addWidget(dlg)

        assert hasattr(dlg, "chk_scan_system_fonts")
        assert hasattr(dlg, "btn_load_fonts")
        assert hasattr(dlg, "lbl_font_info")
        assert hasattr(dlg, "combo_ui_scale")

        # Change scale to 150% and font scanning to False
        scale_idx = dlg.combo_ui_scale.findText("150%")
        assert scale_idx >= 0
        dlg.combo_ui_scale.setCurrentIndex(scale_idx)
        dlg.chk_scan_system_fonts.setChecked(False)

        dlg.save_to_settings()
        assert settings.get_value("view/ui_scale") == "150%"
        assert settings.get_value("fonts/scan_system_fonts") is False

        # Trigger scan button
        dlg.btn_load_fonts.click()
        assert "款系统字体" in dlg.lbl_font_info.text() or "系统字体" in dlg.lbl_font_info.text()

        # Reset
        dlg._on_restore_defaults()
        assert dlg.combo_ui_scale.currentText() == "100%"
        assert dlg.chk_scan_system_fonts.isChecked() is True
    finally:
        settings.reset_defaults()
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_application_look(app, DEFAULT_SETTINGS["theme/active_theme"])


def test_suite_theme_dialog_cards_and_switching(qtbot):
    """Verify unified ThemeDialog orthogonal 6-color x 3-style switching and revert."""
    from atboffice.core.settings import get_app_settings
    from atboffice.ui.dialogs.theme_dialog import SuiteThemeDialog, ThemeDialog

    assert SuiteThemeDialog is ThemeDialog
    settings = get_app_settings()
    prev_theme = settings.get_value("theme/active_theme", "apple")
    prev_style = settings.get_value("theme/ui_style", "classic")
    try:
        dlg = SuiteThemeDialog()
        qtbot.addWidget(dlg)

        assert len(dlg.color_cards) == 6
        for key in ("apple", "blue", "silver", "olive", "classic", "paper"):
            assert key in dlg.color_cards
            assert dlg.color_cards[key].preview is not None
            assert dlg.color_cards[key].lbl_title.text() != ""

        assert len(dlg.style_cards) == 3
        for skey in ("classic", "paper", "ribbon"):
            assert skey in dlg.style_cards
            assert dlg.style_cards[skey].preview is not None
            assert dlg.style_cards[skey].lbl_title.text() != ""

        # Combine Luna Blue + Paper style
        dlg._on_color_selected("blue")
        dlg._on_style_selected("paper")
        assert dlg.selected_theme == "blue"
        assert dlg.selected_style == "paper"
        assert dlg.color_cards["blue"].is_selected is True
        assert dlg.style_cards["paper"].is_selected is True
        assert dlg.style_cards["paper"].preview.color_theme == "blue"
        assert settings.get_value("theme/active_theme") == "blue"
        assert settings.get_value("theme/ui_style") == "paper"

        # Switch to Warm Paper + Ribbon and accept
        dlg._on_color_selected("paper")
        dlg._on_style_selected("ribbon")
        assert dlg.selected_theme == "paper"
        assert dlg.selected_style == "ribbon"
        dlg._on_accept()
        assert settings.get_value("theme/active_theme") == "paper"
        assert settings.get_value("theme/ui_style") == "ribbon"

        # Verify ThemeDialog(mode="suite") reverts both dimensions on reject
        suite_dlg = ThemeDialog(mode="suite")
        qtbot.addWidget(suite_dlg)
        assert len(suite_dlg.color_cards) == 6
        assert len(suite_dlg.style_cards) == 3
        suite_dlg._on_color_selected("olive")
        suite_dlg._on_style_selected("classic")
        suite_dlg._on_reject()
        assert settings.get_value("theme/active_theme") == "paper"
        assert settings.get_value("theme/ui_style") == "ribbon"
    finally:
        settings.set_value("theme/active_theme", prev_theme)
        settings.set_value("theme/ui_style", prev_style)


def test_suite_classic_card_applies_luna_blue_not_windows_classic(qtbot):
    """Verify distinct Luna Blue vs Windows Classic cards and legacy suite_card_theme helper."""
    from atboffice.core.settings import get_app_settings
    from atboffice.ui.dialogs.theme_dialog import SuiteThemeDialog, suite_card_theme

    assert suite_card_theme("classic", "paper") == "blue"
    assert suite_card_theme("classic", "silver") == "silver"

    settings = get_app_settings()
    prev_theme = settings.get_value("theme/active_theme", "blue")
    prev_style = settings.get_value("theme/ui_style", "classic")
    try:
        settings.set_value("theme/active_theme", "paper")
        settings.set_value("theme/ui_style", "paper")
        dlg = SuiteThemeDialog()
        qtbot.addWidget(dlg)

        dlg._on_color_selected("blue")
        assert dlg.color_cards["blue"].is_selected is True
        assert dlg.color_cards["classic"].is_selected is False
        assert settings.get_value("theme/active_theme") == "blue"
        assert settings.get_value("theme/ui_style") == "paper"

        dlg._on_color_selected("classic")
        assert dlg.color_cards["classic"].is_selected is True
        assert settings.get_value("theme/active_theme") == "classic"
        dlg._on_reject()
        assert settings.get_value("theme/active_theme") == "paper"
        assert settings.get_value("theme/ui_style") == "paper"
    finally:
        settings.set_value("theme/active_theme", prev_theme)
        settings.set_value("theme/ui_style", prev_style)


def test_update_dialog_init_and_actions(qtbot):
    """Verify UpdateDialog release notes display and download action."""
    from atboffice.core.updater import VersionInfo
    from atboffice.ui.dialogs.update_dialog import UpdateDialog

    info = VersionInfo(
        version="2.0.0",
        tag_name="v2.0.0",
        name="ATBOffice 2.0.0 Release",
        body="Major enhancements and screenshot parity.",
        html_url="https://github.com/aitobox/ATBOffice/releases/tag/v2.0.0",
        published_at="2026-11-02T10:00:00Z",
    )

    dlg = UpdateDialog(info=info, current_version="0.1.0")
    qtbot.addWidget(dlg)

    assert "2.0.0" in dlg.label_version.text()
    assert "0.1.0" in dlg.label_version.text()
    assert "Major enhancements" in dlg.text_notes.toPlainText()
    assert dlg.btn_download.isEnabled()
    assert dlg.btn_later.isEnabled()

    with patch("PySide6.QtGui.QDesktopServices.openUrl") as mock_open:
        dlg._on_download_clicked()
        mock_open.assert_called_once()


def test_license_dialog_search_and_display(qtbot):
    """Verify LicenseDialog OSS components list, filtering, and license text viewer."""
    from atboffice.ui.dialogs.license_dialog import LicenseDialog

    dlg = LicenseDialog()
    qtbot.addWidget(dlg)

    assert dlg.list_widget.count() >= 5
    assert "PySide6" in dlg.list_widget.item(0).text() or "Python" in dlg.list_widget.item(0).text()

    # Right pane displays license content
    assert len(dlg.text_license.toPlainText()) > 20

    # Test filtering search box
    dlg.txt_search.setText("openpyxl")
    assert dlg.list_widget.count() == 1
    assert "openpyxl" in dlg.lbl_comp_name.text()
    assert "MIT" in dlg.lbl_comp_meta.text()

    # Search non-matching term
    dlg.txt_search.setText("non_existent_library_xyz")
    assert dlg.list_widget.count() == 0
    assert "未找到" in dlg.lbl_comp_name.text()

    # Clear filter
    dlg.txt_search.setText("")
    assert dlg.list_widget.count() >= 5

    # Test copy button
    dlg._on_copy_license()


def test_about_dialog_and_license_link(qtbot):
    """Verify AboutDialog product overview and license dialog launcher."""
    from atboffice.ui.dialogs.about_dialog import AboutDialog

    dlg = AboutDialog()
    qtbot.addWidget(dlg)

    assert "ATBOffice" in dlg.lbl_title.text()
    assert "Quire" in dlg.lbl_apps.text()
    assert "Ledger" in dlg.lbl_apps.text()
    assert "Lectern" in dlg.lbl_apps.text()

    with patch("atboffice.ui.dialogs.license_dialog.LicenseDialog.exec") as mock_lic:
        dlg._on_open_licenses()
        mock_lic.assert_called_once()

    with patch("atboffice.core.updater.check_for_updates") as mock_upd:
        dlg._on_check_update()
        mock_upd.assert_called_once()


def test_start_center_all_bottom_buttons_and_wiring(qtbot):
    """Verify StartCenterWindow has themes, settings, about, update buttons wired."""
    win = StartCenterWindow()
    qtbot.addWidget(win)

    assert hasattr(win, "btn_themes")
    assert hasattr(win, "btn_settings")
    assert hasattr(win, "btn_about")
    assert hasattr(win, "btn_update")

    with patch.object(win, "show_theme_dialog") as mock_thm:
        win.btn_themes.click()
        mock_thm.assert_called_once()

    with patch.object(win, "show_options_dialog") as mock_opt:
        win.btn_settings.click()
        mock_opt.assert_called_once()

    with patch.object(win, "show_about") as mock_abt:
        win.btn_about.click()
        mock_abt.assert_called_once()

    with patch.object(win, "check_for_updates") as mock_upd:
        win.btn_update.click()
        mock_upd.assert_called_once()


def test_start_center_retranslate_full_coverage(qtbot):
    """Verify StartCenterWindow retranslate_ui updates all buttons and labels."""
    from atboffice.core.i18n import load_locale

    win = StartCenterWindow()
    qtbot.addWidget(win)

    load_locale("en")
    win.retranslate_ui()
    assert win.btn_themes.text() == "Theme"
    assert win.btn_settings.text() == "Options"
    assert win.btn_about.text() == "About"
    assert any(card.lbl_title.text() == "Blank document" for card in win.template_cards)
    assert "Text Document" in next(
        lbl.text() for lbl, _, _ in win._template_sections if "Text" in lbl.text()
    )
    assert "Open" in win.menu_bar.action_map["open"].text()

    load_locale("zh-CN")
    win.retranslate_ui()
    assert win.btn_themes.text() == "主题"
    assert win.btn_settings.text() == "选项"
    assert win.btn_about.text() == "关于"
    assert any(card.lbl_title.text() == "空白文档" for card in win.template_cards)
