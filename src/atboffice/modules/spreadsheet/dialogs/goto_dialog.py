# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger Edit > Go To (F5 / Ctrl+G): jump to a reference or defined name (issue 597)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr


class LedgerGoToDialog(QDialog):
    """Excel's Go To: a list of names and a Reference box."""

    def __init__(self, names: list[str] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.lbl_list = QLabel(self)
        self.list_names = QListWidget(self)
        self.list_names.addItems(list(names or []))
        self.lbl_ref = QLabel(self)
        self.edit_ref = QLineEdit(self)
        self.lbl_ref.setBuddy(self.edit_ref)
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        for w in (self.lbl_list, self.list_names, self.lbl_ref, self.edit_ref, self.button_box):
            layout.addWidget(w)
        self.list_names.currentTextChanged.connect(self.edit_ref.setText)
        self.list_names.itemDoubleClicked.connect(lambda _item: self.accept())
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("定位"))
        self.lbl_list.setText(safe_tr("定位(&G):"))
        self.lbl_ref.setText(safe_tr("引用位置(&R):"))

    def reference(self) -> str:
        return self.edit_ref.text().strip()


def ask_goto_reference(names: list[str], parent: QWidget | None = None) -> str | None:
    """Show the dialog; return the typed or picked reference, or None if cancelled."""
    dlg = LedgerGoToDialog(names, parent)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return dlg.reference() or None
