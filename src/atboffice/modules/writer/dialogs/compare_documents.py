# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Review > Compare: the two versions of a document and whose name the changes get (#929)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr


class CompareDocumentsDialog(QDialog):
    def __init__(
        self, revised: str, author: str, file_filter: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.file_filter = file_filter
        self.edit_original, self.btn_original = self._file_box("")
        self.edit_revised, self.btn_revised = self._file_box(revised)
        self.edit_author = QLineEdit(author, self)
        self.form = QFormLayout()
        self.labels = [QLabel(self) for _ in range(3)]
        for label, edit, button in (
            (self.labels[0], self.edit_original, self.btn_original),
            (self.labels[1], self.edit_revised, self.btn_revised),
        ):
            row = QHBoxLayout()
            row.addWidget(edit)
            row.addWidget(button)
            label.setBuddy(edit)
            self.form.addRow(label, row)
        self.labels[2].setBuddy(self.edit_author)
        self.form.addRow(self.labels[2], self.edit_author)
        self.note = QLabel(self)
        self.note.setWordWrap(True)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self)
        root.addLayout(self.form)
        root.addWidget(self.note)
        root.addWidget(self.buttons)
        self.retranslate_ui()
        self.resize(520, self.sizeHint().height())
        self._check()

    def _file_box(self, path: str) -> tuple[QLineEdit, QPushButton]:
        edit = QLineEdit(path, self)
        edit.textChanged.connect(self._check)
        button = QPushButton(self)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: self._browse(edit))
        return edit, button

    def _browse(self, edit: QLineEdit) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, safe_tr("比较文档"), edit.text(), self.file_filter
        )
        if path:
            edit.setText(path)

    def _check(self) -> None:
        if hasattr(self, "buttons"):
            ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
            ok.setEnabled(all(p and Path(p).is_file() for p in self.paths()))

    def paths(self) -> tuple[str, str]:
        """The original and the revised document."""
        return self.edit_original.text().strip(), self.edit_revised.text().strip()

    def author(self) -> str:
        return self.edit_author.text().strip()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("比较文档"))
        texts = ("原文档(&O):", "修订的文档(&R):", "更改者显示为(&B):")
        for label, text in zip(self.labels, texts):
            label.setText(safe_tr(text))
        for button in (self.btn_original, self.btn_revised):
            button.setText(safe_tr("浏览..."))
        self.note.setText(
            safe_tr("比较已保存的文件，差异在新文档中显示为修订。不比较格式、页眉页脚和脚注。")
        )


__all__ = ["CompareDocumentsDialog"]
