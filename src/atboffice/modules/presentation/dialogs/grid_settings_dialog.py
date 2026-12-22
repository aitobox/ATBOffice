# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View > Show > Grid Settings: spacing, snapping, grid lines and guides (#806)."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

PT_PER_CM = 72.0 / 2.54

#: Spacings offered in the list, in centimetres.
SPACINGS_CM = (0.1, 0.125, 0.2, 0.25, 0.5, 1.0, 1.27, 2.0, 2.5, 5.0)

_CHECKS = (
    ("snap_to_grid", "对象与网格对齐(&G)"),
    ("snap_to_objects", "对象与其他对象对齐(&O)"),
    ("show_grid", "屏幕上显示网格(&D)"),
    ("show_guides", "屏幕上显示绘图参考线(&I)"),
)


class GridSettingsDialog(QDialog):
    """Edits the ``grid_*`` / ``snap_*`` / ``show_*`` Lectern options."""

    def __init__(self, options: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        self.checks: dict[str, QCheckBox] = {}
        self.snap_group = QGroupBox(self)
        self.show_group = QGroupBox(self)
        for i, (key, _label) in enumerate(_CHECKS):
            group = self.snap_group if i < 2 else self.show_group
            if group.layout() is None:
                QVBoxLayout(group)
            box = QCheckBox(group)
            box.setChecked(bool(options.get(key)))
            group.layout().addWidget(box)
            self.checks[key] = box
        self.spacing = QDoubleSpinBox(self)
        self.spacing.setRange(0.1, 5.08)
        self.spacing.setDecimals(2)
        self.spacing.setSingleStep(0.1)
        self.spacing.setValue(float(options.get("grid_spacing", 36.0)) / PT_PER_CM)
        self.presets = QComboBox(self)
        for cm in SPACINGS_CM:
            self.presets.addItem("", cm)
        self.presets.activated.connect(
            lambda i: self.spacing.setValue(float(self.presets.itemData(i)))
        )
        self.form = QFormLayout()
        self.form.addRow(" ", self.spacing)
        self.form.addRow(" ", self.presets)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.snap_group)
        root.addLayout(self.form)
        root.addWidget(self.show_group)
        root.addWidget(self.buttons)
        self.retranslate_ui()

    def values(self) -> dict[str, Any]:
        """The options chosen; the spacing is in points."""
        out: dict[str, Any] = {key: box.isChecked() for key, box in self.checks.items()}
        out["grid_spacing"] = round(self.spacing.value() * PT_PER_CM, 3)
        return out

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("网格线和参考线"))
        self.snap_group.setTitle(safe_tr("对齐"))
        self.show_group.setTitle(safe_tr("显示"))
        for key, label in _CHECKS:
            self.checks[key].setText(safe_tr(label))
        for widget, label in ((self.spacing, "间距(&P):"), (self.presets, "常用间距(&C):")):
            self.form.labelForField(widget).setText(safe_tr(label))
        self.spacing.setSuffix(" " + safe_tr("厘米"))
        for i, cm in enumerate(SPACINGS_CM):
            self.presets.setItemText(i, safe_tr("{0} 厘米").format(f"{cm:g}"))


__all__ = ["GridSettingsDialog", "PT_PER_CM"]
