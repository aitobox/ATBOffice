# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word 2003 Paste Special dialog for Quire: choose the clipboard format to paste (#573)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

# Format key -> (list label, description), zh-CN source text.
FORMATS: dict[str, tuple[str, str]] = {
    "quire": (
        "Quire 文档对象",
        "粘贴文字、图片、表格和段落格式。",
    ),
    "lectern": (
        "Lectern 幻灯片对象",
        "粘贴形状、图片、表格及其格式。",
    ),
    "html": (
        "HTML 格式",
        "粘贴带字符和段落格式的文字、图片和表格。",
    ),
    "picture": ("图片", "将剪贴板中的图片粘贴为图片。"),
    "text": ("无格式文本", "只粘贴文字，使用插入点处的格式。"),
}


def available_formats(mime: Any, has_fragment: bool, own: str = "quire") -> list[str]:
    """The format keys the clipboard ``mime`` can be pasted as, best first.

    ``own`` is the editor's own format, there when ``has_fragment`` is set.
    """
    out: list[str] = []
    if has_fragment:
        out.append(own)
    if mime is None:
        return out
    if mime.hasHtml():
        out.append("html")
    if mime.hasImage():
        out.append("picture")
    if mime.hasText() and mime.text():
        out.append("text")
    return out


class PasteSpecialDialog(QDialog):
    """Lists the clipboard formats; ``selected_format()`` is the chosen key."""

    def __init__(self, formats: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._formats = [f for f in formats if f in FORMATS]
        self.resize(380, 260)
        layout = QVBoxLayout(self)

        self.lbl_as = QLabel(self)
        layout.addWidget(self.lbl_as)
        self.list_formats = QListWidget(self)
        self.list_formats.setObjectName("PasteSpecialFormats")
        for key in self._formats:
            item = QListWidgetItem(self.list_formats)
            item.setData(Qt.ItemDataRole.UserRole, key)
        self.lbl_as.setBuddy(self.list_formats)
        layout.addWidget(self.list_formats)

        self.lbl_result = QLabel(self)
        self.lbl_result.setWordWrap(True)
        layout.addWidget(self.lbl_result)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        layout.addWidget(self.button_box)

        self.list_formats.currentRowChanged.connect(self._update_result)
        self.list_formats.itemDoubleClicked.connect(lambda _item: self.accept())
        self.retranslate_ui()
        if self._formats:
            self.list_formats.setCurrentRow(0)

    def selected_format(self) -> str:
        row = self.list_formats.currentRow()
        return self._formats[row] if 0 <= row < len(self._formats) else ""

    def _update_result(self, row: int) -> None:
        if 0 <= row < len(self._formats):
            self.lbl_result.setText(safe_tr(FORMATS[self._formats[row]][1]))
        else:
            self.lbl_result.clear()

    def retranslate_ui(self) -> None:
        """Update texts upon language change."""
        self.setWindowTitle(safe_tr("选择性粘贴"))
        self.lbl_as.setText(safe_tr("形式(&A):"))
        for row, key in enumerate(self._formats):
            item = self.list_formats.item(row)
            if item is not None:
                item.setText(safe_tr(FORMATS[key][0]))
        self._update_result(self.list_formats.currentRow())
