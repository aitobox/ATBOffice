# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Slide Master > Master Layout: which placeholders the slide master has (#827)."""

from __future__ import annotations

from collections.abc import Collection

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QGroupBox, QVBoxLayout, QWidget

from atboffice.core.i18n import safe_tr

#: (key, Chinese label). A master always has its title and text.
_PLACEHOLDERS = (
    ("title", "标题占位符"),
    ("body", "文本占位符"),
    ("dt", "日期占位符"),
    ("sldNum", "幻灯片编号占位符"),
    ("ftr", "页脚占位符"),
)
_FIXED = ("title", "body")


class MasterLayoutDialog(QDialog):
    """Check boxes for the date, slide number and footer placeholders."""

    def __init__(self, present: Collection[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        self.group = QGroupBox(self)
        box = QVBoxLayout(self.group)
        self.checks: dict[str, QCheckBox] = {}
        for key, _label in _PLACEHOLDERS:
            check = QCheckBox(self.group)
            check.setChecked(key in _FIXED or key in present)
            check.setEnabled(key not in _FIXED)
            box.addWidget(check)
            self.checks[key] = check
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.group)
        root.addWidget(self.buttons)
        self.retranslate_ui()

    def values(self) -> dict[str, bool]:
        """Parameters for ``lectern.master.set_footers``."""
        return {
            "date": self.checks["dt"].isChecked(),
            "number": self.checks["sldNum"].isChecked(),
            "footer": self.checks["ftr"].isChecked(),
        }

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("母版版式"))
        self.group.setTitle(safe_tr("占位符"))
        for key, label in _PLACEHOLDERS:
            self.checks[key].setText(safe_tr(label))


__all__ = ["MasterLayoutDialog"]
