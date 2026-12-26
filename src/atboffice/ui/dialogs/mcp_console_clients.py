# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The MCP Console's settings to paste into an agent, and a connection test."""

from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.mcp.client_config import (
    CLIENTS,
    GENERIC_HTTP,
    client_config,
    config_location,
    launch_command,
)
from atboffice.mcp.self_test import SelfTestResult, run_self_test
from atboffice.ui.components.mcp_controller import McpController


class McpClientsTab(QWidget):
    """Pick a client, copy its settings, try the connection."""

    _tested = Signal(object)

    def __init__(self, controller: McpController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._testing = False
        self._result: SelfTestResult | None = None
        self._build_ui()
        self.retranslate_ui()
        controller.changed.connect(self.refresh)
        self._tested.connect(self._show_result)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        choice = QHBoxLayout()
        self.lbl_client = QLabel(self)
        choice.addWidget(self.lbl_client)
        self.combo_client = QComboBox(self)
        for key, name in CLIENTS:
            self.combo_client.addItem(name, key)
        self.combo_client.currentIndexChanged.connect(self.refresh)
        choice.addWidget(self.combo_client)
        choice.addStretch(1)
        layout.addLayout(choice)

        self.rb_live = QRadioButton(self)
        self.rb_live.setChecked(True)
        self.rb_live.toggled.connect(self.refresh)
        layout.addWidget(self.rb_live)
        self.rb_headless = QRadioButton(self)
        layout.addWidget(self.rb_headless)

        self.lbl_location = QLabel(self)
        self.lbl_location.setWordWrap(True)
        layout.addWidget(self.lbl_location)
        self.txt_config = QPlainTextEdit(self)
        self.txt_config.setReadOnly(True)
        self.txt_config.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self.txt_config, stretch=1)

        buttons = QHBoxLayout()
        self.btn_copy = QPushButton(self)
        self.btn_copy.setAutoDefault(False)
        self.btn_copy.clicked.connect(self._copy)
        buttons.addWidget(self.btn_copy)
        self.btn_test = QPushButton(self)
        self.btn_test.setAutoDefault(False)
        self.btn_test.clicked.connect(self.start_test)
        buttons.addWidget(self.btn_test)
        self.lbl_result = QLabel(self)
        self.lbl_result.setWordWrap(True)
        buttons.addWidget(self.lbl_result, stretch=1)
        layout.addLayout(buttons)

    # -- the settings -------------------------------------------------------------------

    @property
    def client(self) -> str:
        return str(self.combo_client.currentData())

    @property
    def headless(self) -> bool:
        return self.rb_headless.isChecked()

    def refresh(self, *_changed: Any) -> None:
        """Show the settings for the chosen client and mode."""
        direct = self.client == GENERIC_HTTP
        status = self._controller.status()
        for button in (self.rb_live, self.rb_headless):
            button.setEnabled(not direct)
        if direct and not status.running:
            text = ""
            where = safe_tr("请先启动 MCP 服务器。")
        elif direct:
            text = client_config(self.client, url=status.url, token=status.token)
            where = safe_tr("服务器每次启动都会生成新的令牌，届时请重新复制。")
        else:
            text = client_config(self.client, headless=self.headless)
            path = config_location(self.client)
            where = (
                safe_tr("将以下内容合并到 {0}", path) if path else safe_tr("在终端中运行以下命令：")
            )
        self.lbl_location.setText(where)
        if text != self.txt_config.toPlainText():
            self.txt_config.setPlainText(text)
        self.btn_copy.setEnabled(bool(text))
        self.btn_test.setEnabled(not self._testing and self._controller.supported and bool(text))

    def _copy(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.txt_config.toPlainText())
            self.lbl_result.setText(safe_tr("已复制到剪贴板"))

    # -- the connection test ----------------------------------------------------------------

    def start_test(self) -> None:
        """Connect as the client would, off the GUI thread: it may take seconds."""
        if self._testing:
            return
        self._testing = True
        self.lbl_result.setText(safe_tr("正在测试连接…"))
        self.btn_test.setEnabled(False)
        # The direct connection is tested through the bridge, which uses it.
        command = launch_command(headless=self.headless and self.client != GENERIC_HTTP)

        def test() -> None:
            result = run_self_test(command.line, command.environment)
            try:
                self._tested.emit(result)
            except RuntimeError:
                return  # The console was closed meanwhile.

        threading.Thread(target=test, name="atboffice-mcp-self-test", daemon=True).start()

    def _show_result(self, result: SelfTestResult) -> None:
        self._testing = False
        self._result = result
        if result.ok:
            text = safe_tr("连接成功，可用工具：{0}", len(result.tools))
        else:
            text = safe_tr("连接失败：{0}", result.problem)
        self.lbl_result.setText(text)
        self.lbl_result.setToolTip(text)
        self.refresh()

    def retranslate_ui(self) -> None:
        """Say everything again in the current language."""
        self.lbl_client.setText(safe_tr("客户端："))
        self.rb_live.setText(
            safe_tr("智能模式：编辑屏幕上打开的文档，ATBOffice 未运行时直接处理文件")
        )
        self.rb_headless.setText(safe_tr("无界面模式：始终直接处理文件，不使用打开的窗口"))
        self.btn_copy.setText(safe_tr("复制"))
        self.btn_test.setText(safe_tr("测试连接"))
        if not self._testing:
            self.lbl_result.setText("")
        self.refresh()
