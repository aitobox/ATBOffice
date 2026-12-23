# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert > Object: choose an Office document to embed or link (#862)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.tools.embedded_objects import OBJECT_TYPES, object_type


class InsertObjectDialog(QDialog):
    """Asks for a file, and whether the deck keeps a copy of it or only a link."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LecternInsertObjectDialog")
        self.setMinimumWidth(440)
        root = QVBoxLayout(self)
        self.lbl_file = QLabel(self)
        self.edit = QLineEdit(self)
        self.edit.textChanged.connect(self._sync_ok)
        self.lbl_file.setBuddy(self.edit)
        self.btn_browse = QPushButton(self)
        self.btn_browse.clicked.connect(self.browse)
        row = QHBoxLayout()
        row.addWidget(self.edit, 1)
        row.addWidget(self.btn_browse)
        self.chk_link = QCheckBox(self)
        self.chk_link.toggled.connect(self._explain)
        self.lbl_result = QLabel(self)
        self.lbl_result.setWordWrap(True)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.lbl_file)
        root.addLayout(row)
        root.addWidget(self.chk_link)
        root.addWidget(self.lbl_result)
        root.addWidget(self.buttons)
        self.retranslate_ui()
        self._sync_ok()

    def path(self) -> str:
        return self.edit.text().strip()

    def link(self) -> bool:
        return self.chk_link.isChecked()

    def browse(self) -> None:
        patterns = " ".join(f"*.{ext}" for ext in OBJECT_TYPES)
        chosen, _filter = QFileDialog.getOpenFileName(
            self, safe_tr("插入对象"), self.path(), f"{safe_tr('Office 文档')} ({patterns})"
        )
        if chosen:
            self.edit.setText(chosen)

    def _sync_ok(self, *_args: object) -> None:
        path = Path(self.path()).expanduser() if self.path() else None
        ready = path is not None and object_type(path.name) is not None and path.is_file()
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ready)

    def _explain(self, *_args: object) -> None:
        self.lbl_result.setText(
            safe_tr("演示文稿只保存指向该文件的链接，文件的更改会反映到演示文稿中。")
            if self.link()
            else safe_tr("将文件的副本保存在演示文稿中，可用创建它的程序打开。")
        )

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("插入对象"))
        self.lbl_file.setText(safe_tr("文件(&F):"))
        self.btn_browse.setText(safe_tr("浏览(&B)..."))
        self.chk_link.setText(safe_tr("链接(&L)"))
        self._explain()


__all__ = ["InsertObjectDialog"]
