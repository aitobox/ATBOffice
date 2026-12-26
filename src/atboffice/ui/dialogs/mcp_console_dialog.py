# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The MCP Console: one place to start the server, watch agents and connect them.

One modeless window for the whole application, whichever window it was opened
from. It belongs to none of them, so it stays when that window closes and never
blocks a document; it does not keep the application running by itself.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import get_i18n_manager, safe_tr
from atboffice.ui.components.mcp_controller import mcp_controller
from atboffice.ui.dialogs.mcp_console_clients import McpClientsTab
from atboffice.ui.dialogs.mcp_console_log import McpLogTab
from atboffice.ui.dialogs.mcp_console_sessions import McpSessionsTab
from atboffice.ui.styles.luna_2003 import current_ui_colors


class McpConsoleDialog(QDialog):
    """Server controls on top; the log, client setup and sessions below."""

    _instance: McpConsoleDialog | None = None

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setModal(False)
        self.setWindowFlag(Qt.WindowType.WindowMinMaxButtonsHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.controller = mcp_controller()
        self._build_ui()
        self.retranslate_ui()
        self.controller.changed.connect(self.refresh)
        get_i18n_manager().locale_changed.connect(self._on_locale_changed)

    @classmethod
    def show_console(cls) -> McpConsoleDialog:
        """Open the console, or bring the one that is open to the front."""
        dialog = cls._instance
        if dialog is None or not is_alive(dialog) or dialog.controller is not mcp_controller():
            dialog = cls._instance = cls()
        if dialog.isMinimized():
            dialog.showNormal()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    # -- building ------------------------------------------------------------------------

    def _build_ui(self) -> None:
        self.resize(820, 560)
        self.setMinimumSize(640, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        server = QHBoxLayout()
        server.setSpacing(8)
        self.lbl_lamp = QLabel("●", self)
        server.addWidget(self.lbl_lamp)
        self.lbl_state = QLabel(self)
        self.lbl_state.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        server.addWidget(self.lbl_state, stretch=1)
        self.lbl_agents = QLabel(self)
        server.addWidget(self.lbl_agents)
        self.lbl_port = QLabel(self)
        server.addWidget(self.lbl_port)
        self.spin_port = QSpinBox(self)
        self.spin_port.setRange(1024, 65535)
        self._saved_port = self.controller.port
        self.spin_port.setValue(self._saved_port)
        self.spin_port.editingFinished.connect(
            lambda: self.controller.set_port(self.spin_port.value())
        )
        self.lbl_port.setBuddy(self.spin_port)
        server.addWidget(self.spin_port)
        self.btn_server = QPushButton(self)
        self.btn_server.setAutoDefault(False)
        self.btn_server.clicked.connect(self._toggle_server)
        server.addWidget(self.btn_server)
        layout.addLayout(server)

        choices = QHBoxLayout()
        choices.setSpacing(16)
        self.chk_auto_start = QCheckBox(self)
        self.chk_auto_start.toggled.connect(self.controller.set_auto_start)
        choices.addWidget(self.chk_auto_start)
        self.chk_restrict = QCheckBox(self)
        self.chk_restrict.toggled.connect(self.controller.set_restricted)
        choices.addWidget(self.chk_restrict)
        choices.addStretch(1)
        layout.addLayout(choices)

        self.lbl_notice = QLabel(self)
        self.lbl_notice.setObjectName("mcpNotice")
        self.lbl_notice.setWordWrap(True)
        self.lbl_notice.setFrameShape(QFrame.Shape.NoFrame)
        layout.addWidget(self.lbl_notice)

        self.tabs = QTabWidget(self)
        self.tab_log = McpLogTab(self.controller, self.tabs)
        self.tab_clients = McpClientsTab(self.controller, self.tabs)
        self.tab_sessions = McpSessionsTab(self.tabs)
        for tab in (self.tab_log, self.tab_clients, self.tab_sessions):
            self.tabs.addTab(tab, "")
        layout.addWidget(self.tabs, stretch=1)

    # -- the server ------------------------------------------------------------------------

    def _toggle_server(self) -> None:
        if self.controller.status().running:
            self.controller.stop()
            return
        self.controller.set_port(self.spin_port.value())
        self.controller.start()

    def refresh(self) -> None:
        """Show the server's state and the person's choices as they are now."""
        status, supported = self.controller.status(), self.controller.supported
        starting = self.controller.starting
        if status.running:
            state = safe_tr("正在监听 {0}", status.url)
        elif starting:
            state = safe_tr("MCP 正在启动…")
        else:
            state = safe_tr("服务器未运行")
        self.lbl_state.setText(state)
        self.lbl_agents.setText(safe_tr("已连接的 AI 助手：{0}", status.agents_connected))
        self.btn_server.setText(
            safe_tr("停止 MCP 服务器") if status.running else safe_tr("启动 MCP 服务器")
        )
        self.btn_server.setEnabled(supported and not starting)
        # A running server keeps its port, so offering another would mislead.
        self.spin_port.setEnabled(supported and not status.running and not starting)
        if self.controller.port != self._saved_port:
            # Changed elsewhere; otherwise leave alone what is being typed here.
            self._saved_port = self.controller.port
            self.spin_port.setValue(self._saved_port)
        for box, checked in (
            (self.chk_auto_start, self.controller.auto_start),
            (self.chk_restrict, self.controller.restricted),
        ):
            box.setEnabled(supported)
            box.setChecked(checked)

        if not supported:
            notice = safe_tr("Mac App Store 版本不支持 MCP，请从官网下载直装版。")
        elif status.last_error:
            notice = safe_tr("无法启动 MCP 服务器：{0}", status.last_error)
        else:
            notice = ""
        self.lbl_notice.setText(notice)
        self.lbl_notice.setVisible(bool(notice))

        colors = current_ui_colors(self)
        lamp = colors.accent if status.running else colors.muted
        self.lbl_lamp.setStyleSheet(f"color: {colors.danger if status.last_error else lamp};")
        self.lbl_notice.setStyleSheet(
            f"QLabel#mcpNotice {{ background: {colors.notice_bg}; color: {colors.notice_text};"
            f" border: 1px solid {colors.notice_border}; padding: 6px; }}"
        )

    # -- language ------------------------------------------------------------------------------

    def _on_locale_changed(self, _locale: str) -> None:
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        """Say everything again in the current language."""
        self.setWindowTitle(safe_tr("AI 助手（MCP）控制台"))
        self.lbl_port.setText(safe_tr("端口："))
        self.chk_auto_start.setText(safe_tr("启动 ATBOffice 时自动开启"))
        self.chk_restrict.setText(safe_tr("仅限当前打开的文档"))
        self.chk_restrict.setToolTip(
            safe_tr("AI 助手只能读取和编辑已在窗口中打开的文档，不能打开、新建或写入其他文件。")
        )
        for index, title in enumerate(
            (safe_tr("通信记录"), safe_tr("客户端设置"), safe_tr("打开的文档"))
        ):
            self.tabs.setTabText(index, title)
        tabs: tuple[Any, ...] = (self.tab_log, self.tab_clients, self.tab_sessions)
        for tab in tabs:
            tab.retranslate_ui()
        self.refresh()
