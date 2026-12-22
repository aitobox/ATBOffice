# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel's "Password" dialog for a workbook saved with a password to modify (#782).

"Book1.xlsx" is reserved by Tóth Tünde.
Enter password for write access, or open read only.
Password: [........]
                      [Read Only] [OK] [Cancel]
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

#: What :meth:`WritePasswordDialog.exec_choice` returns for each button.
CHOICE_WRITE = "write"
CHOICE_READ_ONLY = "read_only"


class WritePasswordDialog(QDialog):
    """Ask for the password to modify, or let the person open the workbook read-only."""

    def __init__(self, file_name: str, reserved_by: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Ledger_WritePasswordDialog")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self._file_name = file_name
        self._reserved_by = reserved_by
        self._read_only = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        self.lbl_reserved = QLabel()
        self.lbl_reserved.setWordWrap(True)
        layout.addWidget(self.lbl_reserved)
        self.lbl_hint = QLabel()
        layout.addWidget(self.lbl_hint)

        row = QHBoxLayout()
        self.lbl_password = QLabel()
        self.edit_password = QLineEdit()
        self.edit_password.setObjectName("Ledger_WritePasswordEdit")
        self.edit_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.lbl_password.setBuddy(self.edit_password)
        row.addWidget(self.lbl_password)
        row.addWidget(self.edit_password, 1)
        layout.addLayout(row)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.btn_read_only = QPushButton()
        self.btn_read_only.setObjectName("Ledger_WritePasswordReadOnly")
        self.btn_ok = QPushButton()
        self.btn_ok.setDefault(True)
        self.btn_cancel = QPushButton()
        for button in (self.btn_read_only, self.btn_ok, self.btn_cancel):
            buttons.addWidget(button)
        layout.addLayout(buttons)

        self.btn_read_only.clicked.connect(self._choose_read_only)
        self.btn_ok.clicked.connect(self.accept)
        self.btn_cancel.clicked.connect(self.reject)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        """Set every visible string in the current language."""
        self.setWindowTitle(safe_tr("密码"))
        if self._reserved_by:
            reserved = safe_tr("“{name}”由“{user}”保留。").format(
                name=self._file_name, user=self._reserved_by
            )
        else:
            reserved = safe_tr("“{name}”受密码保护，只有输入密码才能修改。").format(
                name=self._file_name
            )
        self.lbl_reserved.setText(reserved)
        self.lbl_hint.setText(safe_tr("请输入密码以获取写权限，或以只读方式打开。"))
        self.lbl_password.setText(safe_tr("密码(&P):"))
        self.btn_read_only.setText(safe_tr("只读(&R)"))
        self.btn_ok.setText(safe_tr("确定"))
        self.btn_cancel.setText(safe_tr("取消"))

    def _choose_read_only(self) -> None:
        self._read_only = True
        self.accept()

    def password(self) -> str:
        """The password typed into the dialog."""
        return self.edit_password.text()

    def exec_choice(self) -> str | None:
        """Show the dialog: ``"write"`` for OK, ``"read_only"`` for Read Only, None on Cancel."""
        self._read_only = False
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        return CHOICE_READ_ONLY if self._read_only else CHOICE_WRITE
