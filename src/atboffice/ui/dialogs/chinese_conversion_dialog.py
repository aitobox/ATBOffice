# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Review > Chinese Conversion: the direction and how much to convert (#929)."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr


class ChineseConversionDialog(QDialog):
    """Simplified or Traditional, for the selection or the whole document.

    ``all_label`` names what is converted when not only the selection is.
    """

    def __init__(
        self,
        has_selection: bool,
        parent: QWidget | None = None,
        all_label: str = "转换整篇文档(&A)",
    ) -> None:
        super().__init__(parent)
        self._all_label = all_label
        self.group_direction = QGroupBox(self)
        self.radio_simplified = QRadioButton(self.group_direction)
        self.radio_traditional = QRadioButton(self.group_direction)
        self.radio_simplified.setChecked(True)
        self.directions = QButtonGroup(self)
        inner = QVBoxLayout(self.group_direction)
        for radio in (self.radio_simplified, self.radio_traditional):
            self.directions.addButton(radio)
            inner.addWidget(radio)
        self.check_all = QCheckBox(self)
        self.check_all.setChecked(not has_selection)
        self.check_all.setEnabled(has_selection)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self)
        for part in (self.group_direction, self.check_all, self.buttons):
            root.addWidget(part)
        self.retranslate_ui()

    def values(self) -> dict[str, Any]:
        return {
            "to": "simplified" if self.radio_simplified.isChecked() else "traditional",
            "everything": self.check_all.isChecked(),
        }

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("中文简繁转换"))
        self.group_direction.setTitle(safe_tr("转换方向"))
        self.radio_simplified.setText(safe_tr("繁体中文转换为简体中文(&T)"))
        self.radio_traditional.setText(safe_tr("简体中文转换为繁体中文(&S)"))
        self.check_all.setText(safe_tr(self._all_label))


__all__ = ["ChineseConversionDialog"]
