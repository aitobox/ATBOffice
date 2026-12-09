# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Searchable offline Help & Keyboard Shortcuts dialog for ATBOffice."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.ui.styles.luna_2003 import theme_tokens, ui_font, ui_font_style


class HelpDialog(QDialog):
    """Unified searchable Help Center dialog with topic index and keyboard shortcuts."""

    _TOPICS: tuple[tuple[str, str, str], ...] = (
        (
            "overview",
            "快速入门与概览",
            "ATBOffice 包含三个原生组件：Quire 文字处理、Ledger 电子表格与 Lectern 演示文稿。"
            "按 Alt+Q 可快速搜索并执行菜单或功能区命令；"
            "通过工具 -> 选项可配置界面缩放、默认字体、默认路径与自动保存间隔。",
        ),
        (
            "shortcuts",
            "常用快捷键",
            "Ctrl/Cmd+N 新建 | Ctrl/Cmd+O 打开 | Ctrl/Cmd+S 保存 | Ctrl/Cmd+P 打印 | "
            "Ctrl/Cmd+Z 撤销 | Ctrl/Cmd+Y 重做 | Ctrl/Cmd+F 查找 | Shift+F7 信息检索/同义词库 | "
            "Alt+Q 搜索命令 | F1 打开帮助。",
        ),
        (
            "quire",
            "Quire 文字处理",
            "支持字体段落排版、样式与格式窗格、表格绘制与边框设置、"
            "页眉页脚、修订与批注、艺术字与矢量图形及 DOCX 双向无损读写。",
        ),
        (
            "ledger",
            "Ledger 电子表格",
            "支持公式计算与函数向导、数据透视表、条件格式、"
            "数据有效性、冻结窗格、图表与图形对象及 XLSX 双向读写。",
        ),
        (
            "lectern",
            "Lectern 演示文稿",
            "支持多视图切换（普通视图、幻灯片浏览、备注页）、设计模板与配色方案、"
            "切换与动画、智能图示及全屏放映，支持 PPTX 双向读写。",
        ),
    )

    def __init__(self, parent: QWidget | None = None, *, app_name: str = "") -> None:
        super().__init__(parent)
        self._app_name = app_name or getattr(parent, "app_name", "ATBOffice")
        self.resize(700, 480)
        self.setMinimumSize(540, 380)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        search_row = QHBoxLayout()
        self.lbl_search = QLabel(self)
        self.lbl_search.setFont(ui_font(10, bold=True))
        self.search_edit = QLineEdit(self)
        self.search_edit.setFont(ui_font(10))
        self.search_edit.textChanged.connect(self._filter_topics)
        search_row.addWidget(self.lbl_search)
        search_row.addWidget(self.search_edit, stretch=1)
        root.addLayout(search_row)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.topic_list = QListWidget(splitter)
        self.topic_list.setFont(ui_font(10))
        self.topic_list.setMinimumWidth(190)
        self.topic_list.currentRowChanged.connect(self._on_topic_changed)

        self.content_view = QTextBrowser(splitter)
        self.content_view.setFont(ui_font_style("body"))
        self.content_view.setOpenExternalLinks(False)

        splitter.addWidget(self.topic_list)
        splitter.addWidget(self.content_view)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        root.addWidget(splitter, stretch=1)

        self.button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        self.button_box.rejected.connect(self.close)
        root.addWidget(self.button_box)

        self._apply_theme()
        self.retranslate_ui()
        if self.topic_list.count() > 0:
            self.topic_list.setCurrentRow(0)

    def _apply_theme(self) -> None:
        tok = theme_tokens()
        self.setStyleSheet(
            f"QDialog {{ background: {tok.tb_a}; }}"
            f"QListWidget {{ background: {tok.menu_face}; border: 1px solid {tok.tb_border}; }}"
            f"QTextBrowser {{ background: {tok.menu_face}; border: 1px solid {tok.tb_border};"
            " padding: 8px; }"
        )

    def _filter_topics(self, query: str) -> None:
        needle = query.strip().lower()
        first_visible = -1
        for i in range(self.topic_list.count()):
            item = self.topic_list.item(i)
            key = str(item.data(Qt.ItemDataRole.UserRole) or "")
            body = ""
            title = item.text()
            for t_key, t_title, t_body in self._TOPICS:
                if t_key == key:
                    title = safe_tr(t_title)
                    body = safe_tr(t_body)
                    break
            matched = not needle or needle in title.lower() or needle in body.lower()
            item.setHidden(not matched)
            if matched and first_visible < 0:
                first_visible = i
        if first_visible >= 0 and (
            self.topic_list.currentRow() < 0
            or self.topic_list.item(self.topic_list.currentRow()).isHidden()
        ):
            self.topic_list.setCurrentRow(first_visible)

    def _on_topic_changed(self, row: int) -> None:
        if row < 0 or row >= self.topic_list.count():
            return
        item = self.topic_list.item(row)
        key = str(item.data(Qt.ItemDataRole.UserRole) or "")
        for t_key, t_title, t_body in self._TOPICS:
            if t_key == key:
                title = safe_tr(t_title)
                body = safe_tr(t_body)
                self.content_view.setHtml(f"<h3>{title}</h3><p>{body}</p>")
                return

    def retranslate_ui(self) -> None:
        """Refresh all localized strings in the Help dialog."""
        self.setWindowTitle(safe_tr("帮助文档 — {app_name}").format(app_name=self._app_name))
        self.lbl_search.setText(safe_tr("搜索帮助："))
        self.search_edit.setPlaceholderText(safe_tr("输入关键字过滤主题或快捷键…"))
        cur = self.topic_list.currentRow()
        self.topic_list.clear()
        for t_key, t_title, _t_body in self._TOPICS:
            it = QListWidgetItem(safe_tr(t_title), self.topic_list)
            it.setData(Qt.ItemDataRole.UserRole, t_key)
        if 0 <= cur < self.topic_list.count():
            self.topic_list.setCurrentRow(cur)
        elif self.topic_list.count() > 0:
            self.topic_list.setCurrentRow(0)
        self._filter_topics(self.search_edit.text())
