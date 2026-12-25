# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert > Sparklines: the numbers to show and the cells to show them in (#970)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

KIND_LABELS = (("line", "折线图"), ("column", "柱形图"), ("win_loss", "盈亏"))


class SparklineDialog(QDialog):
    def __init__(
        self, kind: str, data: str = "", location: str = "", parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.combo_kind = QComboBox(self)
        for key, _label in KIND_LABELS:
            self.combo_kind.addItem("", key)
        self.combo_kind.setCurrentIndex(max(0, self.combo_kind.findData(kind)))
        self.edit_data = QLineEdit(data, self)
        self.edit_location = QLineEdit(location, self)
        self.form = QFormLayout()
        for field in (self.combo_kind, self.edit_data, self.edit_location):
            self.form.addRow(" ", field)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.edit_data.textChanged.connect(self._sync)
        self.edit_location.textChanged.connect(self._sync)
        root = QVBoxLayout(self)
        root.addLayout(self.form)
        root.addWidget(self.buttons)
        self.retranslate_ui()
        self._sync()
        (self.edit_location if data else self.edit_data).setFocus()

    def _sync(self) -> None:
        ready = bool(self.edit_data.text().strip() and self.edit_location.text().strip())
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ready)

    def values(self) -> dict[str, str]:
        return {
            "kind": str(self.combo_kind.currentData()),
            "data": self.edit_data.text().strip(),
            "location": self.edit_location.text().strip(),
        }

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("插入迷你图"))
        for i, (_key, label) in enumerate(KIND_LABELS):
            self.combo_kind.setItemText(i, safe_tr(label))
        self.form.labelForField(self.combo_kind).setText(safe_tr("类型(&T):"))
        self.form.labelForField(self.edit_data).setText(safe_tr("数据范围(&D):"))
        self.form.labelForField(self.edit_location).setText(safe_tr("位置范围(&L):"))


__all__ = ["KIND_LABELS", "SparklineDialog"]
