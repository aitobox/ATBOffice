# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table Tools > Layout > Cell Margins > Custom Margins (#827)."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.dialogs.grid_settings_dialog import PT_PER_CM

#: In the order of a cell's margins: left, top, right, bottom.
_SIDES = ("左(&L):", "上(&T):", "右(&R):", "下(&B):")


class CellMarginsDialog(QDialog):
    """Asks for the four margins of a cell; they are points outside, centimetres on screen."""

    def __init__(self, margins: Sequence[float], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        self.form = QFormLayout()
        self.spins: list[QDoubleSpinBox] = []
        for value in margins:
            spin = QDoubleSpinBox(self)
            spin.setRange(0.0, 5.08)
            spin.setDecimals(2)
            spin.setSingleStep(0.1)
            spin.setValue(value / PT_PER_CM)
            self.form.addRow(" ", spin)
            self.spins.append(spin)
        self._start = [spin.value() for spin in self.spins]
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addLayout(self.form)
        root.addWidget(self.buttons)
        self.retranslate_ui()

    def values(self) -> list[float | None]:
        """Left, top, right and bottom in points; None for a side left alone."""
        return [
            None if spin.value() == start else round(spin.value() * PT_PER_CM, 2)
            for spin, start in zip(self.spins, self._start)
        ]

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("单元格边距"))
        for spin, label in zip(self.spins, _SIDES):
            self.form.labelForField(spin).setText(safe_tr(label))
            spin.setSuffix(" " + safe_tr("厘米"))


__all__ = ["CellMarginsDialog"]
