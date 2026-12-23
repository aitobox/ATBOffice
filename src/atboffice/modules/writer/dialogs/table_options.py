# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table Tools > Layout > Cell Margins: Word's Table Options dialog (#870)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

PT_PER_CM = 72.0 / 2.54
#: Command parameter, key in ``TableProperties.cell_mar``, label.
_SIDES = (
    ("top", "t", "上(&T):"),
    ("bottom", "b", "下(&B):"),
    ("left", "l", "左(&L):"),
    ("right", "r", "右(&R):"),
)


class TableOptionsDialog(QDialog):
    """Default cell margins and cell spacing: points outside, centimetres on screen."""

    def __init__(
        self, margins: Mapping[str, float], spacing: float, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.group_margins = QGroupBox(self)
        self.form = QFormLayout(self.group_margins)
        self.spins: dict[str, QDoubleSpinBox] = {}
        for param, key, _label in _SIDES:
            self.spins[param] = self._box(margins.get(key, 0.0))
            self.form.addRow(" ", self.spins[param])
        self.group_spacing = QGroupBox(self)
        row = QHBoxLayout(self.group_spacing)
        self.check_spacing = QCheckBox(self.group_spacing)
        self.check_spacing.setChecked(spacing > 0)
        self.spin_spacing = self._box(spacing)
        self.spin_spacing.setEnabled(spacing > 0)
        self.check_spacing.toggled.connect(self.spin_spacing.setEnabled)
        row.addWidget(self.check_spacing)
        row.addWidget(self.spin_spacing)
        self._start = {name: spin.value() for name, spin in self.spins.items()}
        self._start_spacing = self._spacing_cm()
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self)
        root.addWidget(self.group_margins)
        root.addWidget(self.group_spacing)
        root.addWidget(self.buttons)
        self.retranslate_ui()

    def _box(self, points: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(self)
        spin.setRange(0.0, 55.87)
        spin.setDecimals(2)
        spin.setSingleStep(0.1)
        spin.setValue(points / PT_PER_CM)
        return spin

    def _spacing_cm(self) -> float:
        return self.spin_spacing.value() if self.check_spacing.isChecked() else 0.0

    def values(self) -> dict[str, Any]:
        """Parameters of ``quire.table.set_margins`` for what was changed; {} for nothing."""
        out = {
            name: round(spin.value() * PT_PER_CM, 2)
            for name, spin in self.spins.items()
            if spin.value() != self._start[name]
        }
        if self._spacing_cm() != self._start_spacing:
            out["spacing"] = round(self._spacing_cm() * PT_PER_CM, 2)
        return out

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("表格选项"))
        self.group_margins.setTitle(safe_tr("默认单元格边距"))
        self.group_spacing.setTitle(safe_tr("默认单元格间距"))
        self.check_spacing.setText(safe_tr("允许调整单元格间距(&S)"))
        for name, _key, label in _SIDES:
            spin = self.spins[name]
            self.form.labelForField(spin).setText(safe_tr(label))
            spin.setSuffix(" " + safe_tr("厘米"))
        self.spin_spacing.setSuffix(" " + safe_tr("厘米"))


__all__ = ["PT_PER_CM", "TableOptionsDialog"]
