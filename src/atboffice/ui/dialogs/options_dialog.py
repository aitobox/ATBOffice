# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Comprehensive multi-tab Options preference dialog for ATBOffice."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFontComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import (
    LOCALE_DISPLAY_NAMES,
    SUPPORTED_LOCALES,
    SYSTEM_LOCALE_OPTION,
    load_locale,
    safe_tr,
)
from atboffice.core.settings import (
    DEFAULT_SETTINGS,
    SAVE_FORMAT_CHOICES,
    get_app_settings,
    save_format_key,
)
from atboffice.core.window_manager import WindowManager
from atboffice.ui.styles.luna_2003 import current_ui_colors
from atboffice.utils.font_registry import scan_system_fonts

logger = logging.getLogger(__name__)

#: The dialog is never smaller than this, nor than its controls need.
_SMALLEST = QSize(480, 360)

if TYPE_CHECKING:
    pass


def _save_format_label(app_type: str) -> str:
    """Caption of ``app_type``'s default save format row."""
    labels = {
        "quire": safe_tr("文档默认保存格式："),
        "ledger": safe_tr("工作簿默认保存格式："),
        "lectern": safe_tr("演示文稿默认保存格式："),
    }
    return labels.get(app_type, app_type)


class OptionsDialog(QDialog):
    """Universal multi-tab preferences configuration dialog."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = get_app_settings()
        self._build_ui()
        self.load_from_settings()
        self.retranslate_ui()

    def _build_ui(self) -> None:
        self.resize(540, 420)
        self.setMinimumSize(_SMALLEST)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        self.tab_widget = QTabWidget(self)
        main_layout.addWidget(self.tab_widget)

        # Tab 1: General
        self.tab_general = QWidget()
        self._build_general_tab()
        self.tab_widget.addTab(self.tab_general, "")

        # Tab 2: View
        self.tab_view = QWidget()
        self._build_view_tab()
        self.tab_widget.addTab(self.tab_view, "")

        # Tab 3: Edit
        self.tab_edit = QWidget()
        self._build_edit_tab()
        self.tab_widget.addTab(self.tab_edit, "")

        # Tab 4: Save
        self.tab_save = QWidget()
        self._build_save_tab()
        self.tab_widget.addTab(self.tab_save, "")

        # Tab 5: Language
        self.tab_language = QWidget()
        self._build_language_tab()
        self.tab_widget.addTab(self.tab_language, "")

        # Tab 6: AI assistant
        self.tab_agent = QWidget()
        agent_layout = QVBoxLayout(self.tab_agent)
        agent_layout.setContentsMargins(14, 14, 14, 14)
        agent_layout.addWidget(self._build_agent_group(self.tab_agent))
        agent_layout.addStretch(1)
        self.tab_widget.addTab(self.tab_agent, "")

        # Bottom Button Bar
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(8)

        self.btn_restore_defaults = QPushButton(safe_tr("恢复默认设置"), self)
        self.btn_restore_defaults.clicked.connect(self._on_restore_defaults)
        bottom_bar.addWidget(self.btn_restore_defaults)

        bottom_bar.addStretch(1)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Apply,
            self,
        )
        self.button_box.accepted.connect(self._on_ok)
        self.button_box.rejected.connect(self.reject)
        btn_apply = self.button_box.button(QDialogButtonBox.StandardButton.Apply)
        if btn_apply is not None:
            btn_apply.clicked.connect(self._on_apply)
        bottom_bar.addWidget(self.button_box)

        main_layout.addLayout(bottom_bar)

    # -------------------------------------------------------------------------
    # Tab Builders
    # -------------------------------------------------------------------------
    def _build_general_tab(self) -> None:
        layout = QVBoxLayout(self.tab_general)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        # Default Open Path
        path_box = QHBoxLayout()
        self.txt_default_path = QLineEdit(self.tab_general)
        path_box.addWidget(self.txt_default_path)
        self.btn_browse_path = QPushButton(safe_tr("浏览…"), self.tab_general)
        self.btn_browse_path.clicked.connect(self._on_browse_path)
        path_box.addWidget(self.btn_browse_path)

        self.lbl_default_path = QLabel(safe_tr("默认打开位置："), self.tab_general)
        form.addRow(self.lbl_default_path, path_box)

        # Recent Files Limit
        self.spin_recent_limit = QSpinBox(self.tab_general)
        self.spin_recent_limit.setRange(5, 100)
        self.spin_recent_limit.setValue(20)
        self.lbl_recent_limit = QLabel(safe_tr("最近文件保留上限："), self.tab_general)
        form.addRow(self.lbl_recent_limit, self.spin_recent_limit)

        layout.addLayout(form)

        # Startup Behavior Group
        self.grp_startup = QGroupBox(safe_tr("启动行为"), self.tab_general)
        grp_layout = QVBoxLayout(self.grp_startup)
        grp_layout.setSpacing(8)

        self.rb_start_center = QRadioButton(safe_tr("显示启动中心（推荐）"), self.grp_startup)
        self.rb_start_new_doc = QRadioButton(safe_tr("直接新建空白文档"), self.grp_startup)
        self.start_group = QButtonGroup(self.tab_general)
        self.start_group.addButton(self.rb_start_center, 0)
        self.start_group.addButton(self.rb_start_new_doc, 1)
        self.rb_start_center.setChecked(True)

        grp_layout.addWidget(self.rb_start_center)
        grp_layout.addWidget(self.rb_start_new_doc)
        layout.addWidget(self.grp_startup)

        layout.addStretch(1)

    def _build_agent_group(self, parent: QWidget) -> QGroupBox:
        """The opt-in switch for letting an AI agent edit open documents."""
        self.grp_agent = QGroupBox(safe_tr("AI 助手（MCP）"), parent)
        agent_layout = QVBoxLayout(self.grp_agent)
        agent_layout.setSpacing(8)

        self.chk_mcp_server = QCheckBox(safe_tr("允许 AI 助手在本机编辑打开的文档"), self.grp_agent)
        self.chk_mcp_server.toggled.connect(self._on_mcp_toggled)
        agent_layout.addWidget(self.chk_mcp_server)

        port_box = QHBoxLayout()
        port_box.setSpacing(8)
        self.lbl_mcp_port = QLabel(safe_tr("端口："), self.grp_agent)
        port_box.addWidget(self.lbl_mcp_port)
        self.spin_mcp_port = QSpinBox(self.grp_agent)
        self.spin_mcp_port.setRange(1024, 65535)
        self.spin_mcp_port.setValue(int(DEFAULT_SETTINGS["mcp/port"]))
        port_box.addWidget(self.spin_mcp_port)
        self.btn_mcp_copy = QPushButton(safe_tr("复制连接信息"), self.grp_agent)
        self.btn_mcp_copy.clicked.connect(self._on_copy_mcp_connection)
        port_box.addWidget(self.btn_mcp_copy)
        port_box.addStretch(1)
        agent_layout.addLayout(port_box)

        self.chk_mcp_restrict = QCheckBox(safe_tr("仅限当前打开的文档"), self.grp_agent)
        agent_layout.addWidget(self.chk_mcp_restrict)

        self.lbl_mcp_status = QLabel("", self.grp_agent)
        self.lbl_mcp_status.setWordWrap(True)
        agent_layout.addWidget(self.lbl_mcp_status)

        console_box = QHBoxLayout()
        self.btn_mcp_console = QPushButton(safe_tr("打开 MCP 控制台…"), self.grp_agent)
        self.btn_mcp_console.clicked.connect(self._on_open_mcp_console)
        console_box.addWidget(self.btn_mcp_console)
        console_box.addStretch(1)
        agent_layout.addLayout(console_box)

        self._refresh_mcp_status()
        return self.grp_agent

    def _on_mcp_toggled(self, enabled: bool) -> None:
        """Enable the port and copy controls only while the server is wanted."""
        self._set_mcp_controls_enabled(enabled)
        self._refresh_mcp_status()

    def _refresh_mcp_status(self) -> None:
        """Say whether anything is listening, and where."""
        from atboffice.mcp.lifecycle import mcp_supported
        from atboffice.mcp.server import get_local_server, mcp_available

        if not mcp_supported():
            self.lbl_mcp_status.setText(
                safe_tr("Mac App Store 版本不支持 MCP，请从官网下载直装版。")
            )
            self.chk_mcp_server.setEnabled(False)
            self.chk_mcp_restrict.setEnabled(False)
            self._set_mcp_controls_enabled(False)
            return
        if not mcp_available():
            self.lbl_mcp_status.setText(
                safe_tr('未安装 MCP 组件，请运行 pip install "atboffice[mcp]"')
            )
            self.chk_mcp_server.setEnabled(False)
            self._set_mcp_controls_enabled(False)
            return
        status = get_local_server().status()
        if status.running:
            self.lbl_mcp_status.setText(safe_tr("正在监听 {0}", status.url))
        elif status.last_error:
            self.lbl_mcp_status.setText(safe_tr("无法启动 MCP 服务器：{0}", status.last_error))
        else:
            self.lbl_mcp_status.setText(safe_tr("服务器未运行"))

    def _set_mcp_controls_enabled(self, enabled: bool) -> None:
        for widget in (self.lbl_mcp_port, self.spin_mcp_port, self.btn_mcp_copy):
            widget.setEnabled(enabled)

    def _on_copy_mcp_connection(self) -> None:
        """Put the endpoint and this run's token on the clipboard for the agent."""
        from atboffice.mcp.server import get_local_server

        status = get_local_server().status()
        if not status.running:
            self.lbl_mcp_status.setText(safe_tr("服务器未运行"))
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(f"{status.url} Authorization: Bearer {status.token}")
        self.lbl_mcp_status.setText(safe_tr("连接信息已复制到剪贴板"))

    def _on_open_mcp_console(self) -> None:
        """Go to the console with the choices made here.

        This dialog is modal, so the console could not be used behind it: it
        closes as OK does.
        """
        self._on_ok()
        from atboffice.ui.components.mcp_controller import show_mcp_console

        show_mcp_console()

    def _build_view_tab(self) -> None:
        layout = QVBoxLayout(self.tab_view)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        # UI Scale
        self.combo_ui_scale = QComboBox(self.tab_view)
        self.combo_ui_scale.addItems(["100%", "125%", "150%", "200%"])
        self.lbl_ui_scale = QLabel(safe_tr("界面缩放比率："), self.tab_view)
        form.addRow(self.lbl_ui_scale, self.combo_ui_scale)

        # Status Bar Tip Duration
        self.spin_status_timeout = QSpinBox(self.tab_view)
        self.spin_status_timeout.setRange(1000, 10000)
        self.spin_status_timeout.setSingleStep(500)
        self.spin_status_timeout.setValue(3000)
        self.spin_status_timeout.setSuffix(" ms")
        self.lbl_status_timeout = QLabel(safe_tr("状态栏提示显示时间："), self.tab_view)
        form.addRow(self.lbl_status_timeout, self.spin_status_timeout)

        layout.addLayout(form)

        self.chk_pane_follows = QCheckBox(safe_tr("选中对象时任务窗格自动跟随"), self.tab_view)
        self.chk_pane_follows.setChecked(True)
        layout.addWidget(self.chk_pane_follows)

        # Theme Section
        self.grp_theme_view = QGroupBox(safe_tr("外观与主题"), self.tab_view)
        theme_layout = QHBoxLayout(self.grp_theme_view)
        self.lbl_theme_desc = QLabel(
            safe_tr("ATBOffice 支持自由组合经典与现代配色方案及界面样式（含 Ribbon 功能区）。"),
            self.grp_theme_view,
        )
        theme_layout.addWidget(self.lbl_theme_desc)
        theme_layout.addStretch(1)
        self.btn_open_theme_dialog = QPushButton(safe_tr("打开主题选择器…"), self.grp_theme_view)
        self.btn_open_theme_dialog.clicked.connect(self._on_open_theme_dialog)
        theme_layout.addWidget(self.btn_open_theme_dialog)
        layout.addWidget(self.grp_theme_view)

        layout.addStretch(1)

    def _build_edit_tab(self) -> None:
        layout = QVBoxLayout(self.tab_edit)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        # Default Font
        self.combo_font_family = QFontComboBox(self.tab_edit)
        self.lbl_font_family = QLabel(safe_tr("默认字体："), self.tab_edit)
        form.addRow(self.lbl_font_family, self.combo_font_family)

        # Default Font Size
        self.spin_font_size = QSpinBox(self.tab_edit)
        self.spin_font_size.setRange(6, 72)
        self.spin_font_size.setValue(int(DEFAULT_SETTINGS["edit/default_font_size"]))
        self.spin_font_size.setSuffix(" pt")
        self.lbl_font_size = QLabel(safe_tr("默认字号："), self.tab_edit)
        form.addRow(self.lbl_font_size, self.spin_font_size)

        layout.addLayout(form)

        # Show Gridlines
        self.chk_show_gridlines = QCheckBox(
            safe_tr("在 Ledger 电子表格中默认显示单元格网格线"), self.tab_edit
        )
        self.chk_show_gridlines.setChecked(True)
        layout.addWidget(self.chk_show_gridlines)

        # System Fonts Section
        self.grp_system_fonts = QGroupBox(safe_tr("本机安装字体与扫描"), self.tab_edit)
        font_box_layout = QVBoxLayout(self.grp_system_fonts)
        font_box_layout.setSpacing(6)

        self.chk_scan_system_fonts = QCheckBox(
            safe_tr("启动时扫描并加载本机系统字体"), self.grp_system_fonts
        )
        self.chk_scan_system_fonts.setChecked(True)
        font_box_layout.addWidget(self.chk_scan_system_fonts)

        font_btn_row = QHBoxLayout()
        self.btn_load_fonts = QPushButton(safe_tr("立即扫描本机字体"), self.grp_system_fonts)
        self.btn_load_fonts.clicked.connect(self._on_scan_system_fonts)
        font_btn_row.addWidget(self.btn_load_fonts)

        self.lbl_font_info = QLabel("", self.grp_system_fonts)
        c = current_ui_colors(self)
        self.lbl_font_info.setStyleSheet(f"color: {c.muted}; font-size: 11px;")
        font_btn_row.addWidget(self.lbl_font_info)
        font_btn_row.addStretch(1)
        font_box_layout.addLayout(font_btn_row)

        layout.addWidget(self.grp_system_fonts)

        layout.addStretch(1)

    def _build_save_tab(self) -> None:
        layout = QVBoxLayout(self.tab_save)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        # Auto save interval
        self.spin_auto_save = QSpinBox(self.tab_save)
        self.spin_auto_save.setRange(1, 60)
        self.spin_auto_save.setValue(10)
        self.lbl_auto_save = QLabel(safe_tr("自动恢复信息保存时间间隔："), self.tab_save)
        form.addRow(self.lbl_auto_save, self.spin_auto_save)

        # Default save format of each editor, from the formats it can write.
        self.combo_save_formats: dict[str, QComboBox] = {}
        self.lbl_save_formats: dict[str, QLabel] = {}
        for app_type, choices in SAVE_FORMAT_CHOICES.items():
            combo = QComboBox(self.tab_save)
            combo.addItems(list(choices))
            label = QLabel(_save_format_label(app_type), self.tab_save)
            form.addRow(label, combo)
            self.combo_save_formats[app_type] = combo
            self.lbl_save_formats[app_type] = label

        layout.addLayout(form)
        layout.addStretch(1)

    def _build_language_tab(self) -> None:
        layout = QVBoxLayout(self.tab_language)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        form = QFormLayout()
        form.setSpacing(10)

        self.combo_language = QComboBox(self.tab_language)
        self.combo_language.addItem(safe_tr("跟随系统语言设置"), userData=SYSTEM_LOCALE_OPTION)
        for loc in SUPPORTED_LOCALES:
            disp = LOCALE_DISPLAY_NAMES.get(loc, loc)
            self.combo_language.addItem(disp, userData=loc)

        self.lbl_language = QLabel(safe_tr("界面显示语言："), self.tab_language)
        form.addRow(self.lbl_language, self.combo_language)

        layout.addLayout(form)

        self.lbl_lang_hint = QLabel(
            safe_tr("更改语言并点击应用或确定后，所有窗口将立即动态重绘并刷新语言。"),
            self.tab_language,
        )
        self.lbl_lang_hint.setWordWrap(True)
        c = current_ui_colors(self)
        self.lbl_lang_hint.setStyleSheet(f"color: {c.muted}; font-size: 11px;")
        layout.addWidget(self.lbl_lang_hint)

        layout.addStretch(1)

    # -------------------------------------------------------------------------
    # Data Loading and Saving
    # -------------------------------------------------------------------------
    def load_from_settings(self) -> None:
        """Load stored settings values into dialog controls."""
        # General
        def_path = self.settings.get_value("general/default_open_path", str(Path.home()))
        self.txt_default_path.setText(str(def_path))
        self.spin_recent_limit.setValue(
            int(self.settings.get_value("general/recent_files_limit", 20))
        )
        start_beh = str(self.settings.get_value("general/start_behavior", "start_center"))
        if start_beh == "new_doc":
            self.rb_start_new_doc.setChecked(True)
        else:
            self.rb_start_center.setChecked(True)

        self.chk_mcp_server.setChecked(
            bool(self.settings.get_value("mcp/enable_local_server", False))
        )
        self.spin_mcp_port.setValue(int(self.settings.get_value("mcp/port", 7345)))
        self.chk_mcp_restrict.setChecked(
            bool(self.settings.get_value("mcp/restrict_to_open_documents", False))
        )
        self._loaded_mcp = (self.chk_mcp_server.isChecked(), self.spin_mcp_port.value())
        self._on_mcp_toggled(self.chk_mcp_server.isChecked())

        # View
        ui_scale = str(self.settings.get_value("view/ui_scale", "100%"))
        scale_idx = self.combo_ui_scale.findText(ui_scale)
        if scale_idx >= 0:
            self.combo_ui_scale.setCurrentIndex(scale_idx)
        self.spin_status_timeout.setValue(
            int(self.settings.get_value("view/status_bar_timeout", 3000))
        )
        self.chk_pane_follows.setChecked(
            bool(self.settings.get_value("view/pane_follows_selection", True))
        )

        # Edit
        font_family = str(self.settings.get_value("edit/default_font_family", "Tahoma"))
        font_idx = self.combo_font_family.findText(font_family)
        if font_idx >= 0:
            self.combo_font_family.setCurrentIndex(font_idx)
        self.spin_font_size.setValue(
            int(
                self.settings.get_value(
                    "edit/default_font_size", DEFAULT_SETTINGS["edit/default_font_size"]
                )
            )
        )
        self.chk_show_gridlines.setChecked(
            bool(self.settings.get_value("edit/show_gridlines", True))
        )
        if hasattr(self, "chk_scan_system_fonts"):
            self.chk_scan_system_fonts.setChecked(
                bool(self.settings.get_value("fonts/scan_system_fonts", True))
            )
            self._update_font_info_text()

        # Save
        self.spin_auto_save.setValue(int(self.settings.get_value("save/auto_save_interval", 10)))
        for app_type, combo in self.combo_save_formats.items():
            fmt_idx = combo.findText(self.settings.get_default_save_format(app_type))
            if fmt_idx >= 0:
                combo.setCurrentIndex(fmt_idx)

        # Language
        current_loc = str(self.settings.get_value("locale/language", SYSTEM_LOCALE_OPTION))
        for i in range(self.combo_language.count()):
            if self.combo_language.itemData(i) == current_loc:
                self.combo_language.setCurrentIndex(i)
                break

    def save_to_settings(self) -> None:
        """Persist dialog controls to AppSettings and synchronize managers."""
        # General
        self.settings.set_value("general/default_open_path", self.txt_default_path.text())
        recent_limit = self.spin_recent_limit.value()
        self.settings.set_value("general/recent_files_limit", recent_limit)
        WindowManager.get_instance().recent_files.set_max_items(recent_limit)

        start_beh = "new_doc" if self.rb_start_new_doc.isChecked() else "start_center"
        self.settings.set_value("general/start_behavior", start_beh)

        self._apply_mcp_settings()

        # View
        old_scale = str(self.settings.get_value("view/ui_scale", "100%"))
        new_scale = self.combo_ui_scale.currentText()
        self.settings.set_value("view/ui_scale", new_scale)
        self.settings.set_value("view/status_bar_timeout", self.spin_status_timeout.value())
        self.settings.set_value("view/pane_follows_selection", self.chk_pane_follows.isChecked())
        if new_scale != old_scale:
            app = QApplication.instance()
            if isinstance(app, QApplication):
                from atboffice.ui.styles.luna_2003 import apply_application_look

                color = str(self.settings.get_value("theme/active_theme", "apple"))
                apply_application_look(app, color)

        # Edit
        self.settings.set_value("edit/default_font_family", self.combo_font_family.currentText())
        self.settings.set_value("edit/default_font_size", self.spin_font_size.value())
        show_grid = self.chk_show_gridlines.isChecked()
        self.settings.set_value("edit/show_gridlines", show_grid)
        if hasattr(self, "chk_scan_system_fonts"):
            self.settings.set_value(
                "fonts/scan_system_fonts", self.chk_scan_system_fonts.isChecked()
            )

        # Save
        auto_save_min = self.spin_auto_save.value()
        self.settings.set_value("save/auto_save_interval", auto_save_min)
        for app_type, combo in self.combo_save_formats.items():
            self.settings.set_value(save_format_key(app_type), combo.currentText())
        WindowManager.get_instance().refresh_recovery_intervals(auto_save_min)

        # Language
        new_loc = self.combo_language.currentData()
        if new_loc:
            old_loc = self.settings.get_value("locale/language", SYSTEM_LOCALE_OPTION)
            self.settings.set_value("locale/language", new_loc)
            if new_loc != old_loc:
                load_locale(new_loc)
                self.retranslate_ui()

        self.settings.sync()

    # -------------------------------------------------------------------------
    # Event Handlers
    # -------------------------------------------------------------------------
    def _on_scan_system_fonts(self) -> None:
        """Scan system fonts and update display information."""
        self._update_font_info_text(force_scan=True)

    def _update_font_info_text(self, force_scan: bool = False) -> None:
        """Update font count info label."""
        if not hasattr(self, "lbl_font_info"):
            return
        try:
            families = scan_system_fonts(force=force_scan)
            count = len(families)
            self.lbl_font_info.setText(safe_tr("已加载 {count} 款系统字体。").format(count=count))
        except Exception:
            self.lbl_font_info.setText(safe_tr("系统字体可用。"))

    def _on_browse_path(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self,
            safe_tr("选择默认打开位置"),
            self.txt_default_path.text() or str(Path.home()),
        )
        if selected:
            self.txt_default_path.setText(selected)

    def _on_open_theme_dialog(self) -> None:
        from atboffice.ui.dialogs.theme_dialog import ThemeDialog

        dlg = ThemeDialog(self)
        dlg.exec()

    def _on_restore_defaults(self) -> None:
        """Restore all controls to default preset settings."""
        self.txt_default_path.setText(str(DEFAULT_SETTINGS["general/default_open_path"]))
        self.spin_recent_limit.setValue(int(DEFAULT_SETTINGS["general/recent_files_limit"]))
        self.rb_start_center.setChecked(True)

        scale_idx = self.combo_ui_scale.findText(str(DEFAULT_SETTINGS["view/ui_scale"]))
        if scale_idx >= 0:
            self.combo_ui_scale.setCurrentIndex(scale_idx)
        self.spin_status_timeout.setValue(int(DEFAULT_SETTINGS["view/status_bar_timeout"]))
        self.chk_pane_follows.setChecked(bool(DEFAULT_SETTINGS["view/pane_follows_selection"]))

        font_idx = self.combo_font_family.findText(
            str(DEFAULT_SETTINGS["edit/default_font_family"])
        )
        if font_idx >= 0:
            self.combo_font_family.setCurrentIndex(font_idx)
        self.spin_font_size.setValue(int(DEFAULT_SETTINGS["edit/default_font_size"]))
        self.chk_show_gridlines.setChecked(bool(DEFAULT_SETTINGS["edit/show_gridlines"]))
        if hasattr(self, "chk_scan_system_fonts"):
            self.chk_scan_system_fonts.setChecked(
                bool(DEFAULT_SETTINGS.get("fonts/scan_system_fonts", True))
            )
            self._update_font_info_text()

        self.chk_mcp_server.setChecked(bool(DEFAULT_SETTINGS["mcp/enable_local_server"]))
        self.spin_mcp_port.setValue(int(DEFAULT_SETTINGS["mcp/port"]))
        self.chk_mcp_restrict.setChecked(bool(DEFAULT_SETTINGS["mcp/restrict_to_open_documents"]))

        self.spin_auto_save.setValue(int(DEFAULT_SETTINGS["save/auto_save_interval"]))
        for app_type, combo in self.combo_save_formats.items():
            fmt_idx = combo.findText(str(DEFAULT_SETTINGS[save_format_key(app_type)]))
            if fmt_idx >= 0:
                combo.setCurrentIndex(fmt_idx)

        def_loc = str(DEFAULT_SETTINGS["locale/language"])
        for i in range(self.combo_language.count()):
            if self.combo_language.itemData(i) == def_loc:
                self.combo_language.setCurrentIndex(i)
                break

    def _apply_mcp_settings(self) -> None:
        """Start or stop the in-app server to match the switch."""
        from atboffice.mcp.lifecycle import mcp_supported
        from atboffice.ui.components.mcp_controller import mcp_controller

        if not mcp_supported():
            return
        wanted = self.chk_mcp_server.isChecked()
        port = self.spin_mcp_port.value()
        # Leave a server the person started or stopped elsewhere alone: OK on some
        # other option must not cut off an agent at work.
        unchanged = (wanted, port) == self._loaded_mcp
        self._loaded_mcp = (wanted, port)
        # Through the controller, so the console and the status bars hear of it.
        controller = mcp_controller()
        controller.set_auto_start(wanted)
        controller.set_port(port)
        controller.set_restricted(self.chk_mcp_restrict.isChecked())

        from atboffice.mcp.server import McpUnavailableError, get_local_server, mcp_available

        if unchanged and not get_local_server().status().last_error:
            self._refresh_mcp_status()
            return
        if not wanted and not mcp_available():
            return
        try:
            server = get_local_server(port=port)
            if wanted and (not server.running or server.port != port):
                server.stop()
                server = get_local_server(port=port)
                server.start()
            elif not wanted and server.running:
                server.stop()
        except McpUnavailableError:
            logger.warning("The MCP SDK is not installed; the in-app server stays off")
            self.chk_mcp_server.setChecked(False)
        except Exception as exc:
            logger.exception("Could not change the in-app MCP server")
            QMessageBox.warning(
                self,
                safe_tr("AI 助手（MCP）"),
                safe_tr("无法完成此操作：{0}", exc),
            )
        self._refresh_mcp_status()

    def _on_apply(self) -> None:
        self.save_to_settings()

    def _on_ok(self) -> None:
        self.save_to_settings()
        self.accept()

    def retranslate_ui(self) -> None:
        """Update localized UI strings dynamically across all tabs."""
        self.setWindowTitle(safe_tr("Options"))

        # Tabs
        self.tab_widget.setTabText(0, safe_tr("General"))
        self.tab_widget.setTabText(1, safe_tr("View"))
        self.tab_widget.setTabText(2, safe_tr("Edit"))
        self.tab_widget.setTabText(3, safe_tr("Save"))
        self.tab_widget.setTabText(4, safe_tr("Language"))
        self.tab_widget.setTabText(5, "MCP")

        # General
        self.lbl_default_path.setText(safe_tr("默认打开位置："))
        self.btn_browse_path.setText(safe_tr("浏览…"))
        self.lbl_recent_limit.setText(safe_tr("最近文件保留上限："))
        self.spin_recent_limit.setSuffix(" " + safe_tr("个文件"))
        self.grp_startup.setTitle(safe_tr("启动行为"))
        self.rb_start_center.setText(safe_tr("显示启动中心（推荐）"))
        self.rb_start_new_doc.setText(safe_tr("直接新建空白文档"))
        self.grp_agent.setTitle(safe_tr("AI 助手（MCP）"))
        self.chk_mcp_server.setText(safe_tr("允许 AI 助手在本机编辑打开的文档"))
        self.lbl_mcp_port.setText(safe_tr("端口："))
        self.btn_mcp_copy.setText(safe_tr("复制连接信息"))
        self.btn_mcp_console.setText(safe_tr("打开 MCP 控制台…"))
        self.chk_mcp_restrict.setText(safe_tr("仅限当前打开的文档"))
        self._refresh_mcp_status()

        # View
        self.lbl_ui_scale.setText(safe_tr("界面缩放比率："))
        self.lbl_status_timeout.setText(safe_tr("状态栏提示显示时间："))
        self.chk_pane_follows.setText(safe_tr("选中对象时任务窗格自动跟随"))
        self.grp_theme_view.setTitle(safe_tr("外观与主题"))
        self.lbl_theme_desc.setText(
            safe_tr("ATBOffice 支持自由组合经典与现代配色方案及界面样式（含 Ribbon 功能区）。")
        )
        self.btn_open_theme_dialog.setText(safe_tr("打开主题选择器…"))

        # Edit
        self.lbl_font_family.setText(safe_tr("默认字体："))
        self.lbl_font_size.setText(safe_tr("默认字号："))
        self.chk_show_gridlines.setText(safe_tr("在 Ledger 电子表格中默认显示单元格网格线"))
        if hasattr(self, "grp_system_fonts"):
            self.grp_system_fonts.setTitle(safe_tr("本机安装字体与扫描"))
        if hasattr(self, "chk_scan_system_fonts"):
            self.chk_scan_system_fonts.setText(safe_tr("启动时扫描并加载本机系统字体"))
        if hasattr(self, "btn_load_fonts"):
            self.btn_load_fonts.setText(safe_tr("立即扫描本机字体"))
        self._update_font_info_text()

        # Save
        self.lbl_auto_save.setText(safe_tr("自动恢复信息保存时间间隔："))
        self.spin_auto_save.setSuffix(" " + safe_tr("分钟"))
        for app_type, label in self.lbl_save_formats.items():
            label.setText(_save_format_label(app_type))

        # Language
        self.lbl_language.setText(safe_tr("界面显示语言："))
        for i in range(self.combo_language.count()):
            if self.combo_language.itemData(i) == SYSTEM_LOCALE_OPTION:
                self.combo_language.setItemText(i, safe_tr("跟随系统语言设置"))
                break
        self.lbl_lang_hint.setText(
            safe_tr("更改语言并点击应用或确定后，所有窗口将立即动态重绘并刷新语言。")
        )

        # Buttons
        self.btn_restore_defaults.setText(safe_tr("恢复默认设置"))
        self._fit_agent_tab()

    def _fit_agent_tab(self) -> None:
        """Wide enough for the AI assistant switches in every language and system font.

        A minimum size of our own keeps the layout from growing the dialog, so it grows
        here: macOS's wider system font squeezed the checkboxes (#1070).
        """
        pages = [self.tab_widget.widget(i) for i in range(self.tab_widget.count())]
        widest = max(page.minimumSizeHint().width() for page in pages)
        chrome = self.minimumSizeHint().width() - widest  # margins and the tab frame
        need = QSize(self.tab_agent.minimumSizeHint().width() + chrome, 0)
        self.setMinimumSize(_SMALLEST.expandedTo(need))
