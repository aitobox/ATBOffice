# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Edit > Go To (Ctrl+G): jump to a page, section or bookmark (#584, Q51)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QWidget,
)

from atboffice.core.i18n import safe_tr

# (target kind, zh-CN source label)
GOTO_TARGETS: tuple[tuple[str, str], ...] = (
    ("page", "页"),
    ("section", "节"),
    ("bookmark", "书签"),
)


class GoToDialog(QDialog):
    """Pick what to go to and type its number or name."""

    def __init__(self, bookmarks: list[str] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bookmarks = list(bookmarks or [])
        layout = QFormLayout(self)

        self.lbl_what = QLabel(self)
        self.combo_what = QComboBox(self)
        for kind, _src in GOTO_TARGETS:
            self.combo_what.addItem("", kind)
        self.lbl_what.setBuddy(self.combo_what)
        layout.addRow(self.lbl_what, self.combo_what)

        self.lbl_value = QLabel(self)
        self.edit_value = QLineEdit(self)
        self.combo_bookmark = QComboBox(self)
        self.combo_bookmark.addItems(self._bookmarks)
        self.combo_bookmark.hide()
        self.lbl_value.setBuddy(self.edit_value)
        layout.addRow(self.lbl_value, self.edit_value)
        layout.addRow("", self.combo_bookmark)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addRow(self.button_box)

        self.combo_what.currentIndexChanged.connect(self._on_kind_changed)
        self.retranslate_ui()

    def _on_kind_changed(self) -> None:
        bookmark = self.target_kind() == "bookmark"
        self.edit_value.setVisible(not bookmark)
        self.combo_bookmark.setVisible(bookmark)
        self.retranslate_ui()

    def target_kind(self) -> str:
        return str(self.combo_what.currentData() or "page")

    def target_value(self) -> str:
        if self.target_kind() == "bookmark":
            return self.combo_bookmark.currentText()
        return self.edit_value.text().strip()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("定位"))
        self.lbl_what.setText(safe_tr("定位目标(&O):"))
        for i, (_kind, src) in enumerate(GOTO_TARGETS):
            self.combo_what.setItemText(i, safe_tr(src))
        self.lbl_value.setText(
            safe_tr("书签名称(&E):")
            if self.target_kind() == "bookmark"
            else safe_tr("请输入页号(&E):")
            if self.target_kind() == "page"
            else safe_tr("请输入节号(&E):")
        )
