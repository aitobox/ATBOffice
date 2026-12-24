# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Format Text Effects: outline, shadow or glow, and reflection of letters (#929)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.drawing.object_styles import COLORS, EFFECTS


@dataclass(frozen=True)
class TextLook:
    """The effects letters have now. ``line`` is a colour or "none"; None is an effect the
    dialog has no entry for."""

    line: str | None = "none"
    line_width: float = 0.75
    effect: str | None = "none"
    reflection: bool = False


class TextEffectsDialog(QDialog):
    """Changes only what the person changes: other effects of the text stay."""

    def __init__(self, look: TextLook, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.look = look
        self.combo_line = QComboBox(self)
        self.combo_line.addItem("", look.line)
        self.spin_width = QDoubleSpinBox(self)
        self.spin_width.setRange(0.25, 50.0)
        self.spin_width.setSingleStep(0.25)
        self.spin_width.setValue(look.line_width)
        self._start_width = self.spin_width.value()
        self.combo_effect = QComboBox(self)
        self.combo_effect.addItem("", look.effect)
        self.check_reflection = QCheckBox(self)
        self.check_reflection.setChecked(look.reflection)
        self.form = QFormLayout()
        self.form.addRow(" ", self.combo_line)
        self.form.addRow(" ", self.spin_width)
        self.form.addRow(" ", self.combo_effect)
        self.form.addRow("", self.check_reflection)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.combo_line.currentIndexChanged.connect(self._sync)
        root = QVBoxLayout(self)
        root.addLayout(self.form)
        root.addWidget(self.buttons)
        self.retranslate_ui()

    def _sync(self) -> None:
        self.spin_width.setEnabled(self.combo_line.currentData() != "none")

    @staticmethod
    def _fill(combo: QComboBox, rows: list[tuple[str | None, str]]) -> None:
        chosen = combo.currentData()
        combo.blockSignals(True)
        combo.clear()
        if chosen not in [key for key, _label in rows]:
            combo.addItem(safe_tr("(当前设置)"), chosen)
        for key, label in rows:
            combo.addItem(safe_tr(label), key)
        combo.setCurrentIndex(max(0, combo.findData(chosen)))
        combo.blockSignals(False)

    def values(self) -> dict[str, Any]:
        """``text_line``, ``text_line_width``, ``text_effect`` and ``text_reflection`` changed."""
        out: dict[str, Any] = {}
        line, effect = self.combo_line.currentData(), self.combo_effect.currentData()
        if line != self.look.line:
            out["text_line"] = line
        if line != "none" and self.spin_width.value() != self._start_width:
            out["text_line_width"] = self.spin_width.value()
        if effect != self.look.effect:
            out["text_effect"] = effect
        if self.check_reflection.isChecked() != self.look.reflection:
            out["text_reflection"] = self.check_reflection.isChecked()
        return out

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("设置文字效果格式"))
        self._fill(
            self.combo_line, [("none", "无轮廓"), *((color, label) for label, color in COLORS)]
        )
        self._fill(self.combo_effect, [(key, row[0]) for key, row in EFFECTS.items()])
        self.form.labelForField(self.combo_line).setText(safe_tr("文本轮廓(&O):"))
        self.form.labelForField(self.spin_width).setText(safe_tr("宽度(&W):"))
        self.form.labelForField(self.combo_effect).setText(safe_tr("阴影和发光(&S):"))
        self.check_reflection.setText(safe_tr("映像(&R)"))
        self.spin_width.setSuffix(" " + safe_tr("磅"))
        self._sync()


__all__ = ["TextEffectsDialog", "TextLook"]
