# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert > Table for Lectern: ask for the number of columns and rows (PowerPoint 2003)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

MAX_TABLE_DIM = 75


class LecternInsertTableDialog(QDialog):
    """Number of columns and rows for a new slide table (defaults 5 x 2, as in PowerPoint)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        initial_cols: int = 5,
        initial_rows: int = 2,
    ) -> None:
        super().__init__(parent)
        self.setModal(True)

        self.spin_cols = QSpinBox(self)
        self.spin_cols.setRange(1, MAX_TABLE_DIM)
        self.spin_cols.setValue(max(1, min(MAX_TABLE_DIM, initial_cols)))
        self.spin_rows = QSpinBox(self)
        self.spin_rows.setRange(1, MAX_TABLE_DIM)
        self.spin_rows.setValue(max(1, min(MAX_TABLE_DIM, initial_rows)))

        self.label_cols = QLabel(self)
        self.label_cols.setBuddy(self.spin_cols)
        self.label_rows = QLabel(self)
        self.label_rows.setBuddy(self.spin_rows)

        form = QFormLayout()
        form.addRow(self.label_cols, self.spin_cols)
        form.addRow(self.label_rows, self.spin_rows)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.buttons)

        self.retranslate_ui()

    def dimensions(self) -> tuple[int, int]:
        """Return ``(columns, rows)``."""
        return self.spin_cols.value(), self.spin_rows.value()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("插入表格"))
        self.label_cols.setText(safe_tr("列数(&C):"))
        self.label_rows.setText(safe_tr("行数(&R):"))
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok is not None:
            ok.setText(safe_tr("确定"))
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel is not None:
            cancel.setText(safe_tr("取消"))
