# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Animations > Animation > More options: direction, amount and timing of an effect (#862)."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.animation_directions import EFFECT_DIRECTIONS
from atboffice.modules.presentation.models.slide import Animation
from atboffice.modules.presentation.slideshow.animations import effect_display_name
from atboffice.modules.presentation.views.animation_pane import _DIR_ZH

_STARTS = (("单击时", "click"), ("与上一动画同时", "with"), ("上一动画之后", "after"))
#: Effects with an amount -> its unit and largest value.
_AMOUNTS = {"spin": ("°", 3600.0), "growShrink": ("%", 1000.0)}


class EffectOptionsDialog(QDialog):
    """Shows the options ``anim`` has; :meth:`changes` returns the ones that were changed."""

    def __init__(self, anim: Animation, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LecternEffectOptionsDialog")
        self._anim = anim
        root = QVBoxLayout(self)
        self.form = QFormLayout()
        self._labels: list[tuple[QWidget, str]] = []

        self.combo_dir = QComboBox(self)
        for key, name, _code in EFFECT_DIRECTIONS.get(anim.eff, ()):
            self.combo_dir.addItem(safe_tr(_DIR_ZH.get(name, name)), key)
        self.combo_dir.setCurrentIndex(max(0, self.combo_dir.findData(anim.dir)))
        self.combo_dir.setEnabled(self.combo_dir.count() > 0)
        self._add("方向(&D):", self.combo_dir)

        unit, most = _AMOUNTS.get(anim.eff, ("", 0.0)) if anim.cls == "emph" else ("", 0.0)
        self.spin_amount = self._spin(1.0 if unit else 0.0, most, 5.0, 0)
        self.spin_amount.setSuffix(unit)
        self.spin_amount.setValue(float(anim.amount or 0.0))
        self.spin_amount.setEnabled(bool(unit))
        self._add("数量(&A):", self.spin_amount)

        self.combo_start = QComboBox(self)
        for label, code in _STARTS:
            self.combo_start.addItem(safe_tr(label), code)
        self.combo_start.setCurrentIndex(max(0, self.combo_start.findData(anim.start)))
        self._add("开始(&S):", self.combo_start)

        self.spin_delay = self._spin(0.0, 3600.0, 0.25, 2)
        self.spin_delay.setValue(anim.delay / 1000.0)
        self._add("延迟(&E):", self.spin_delay)
        self.spin_dur = self._spin(0.0, 3600.0, 0.25, 2)
        self.spin_dur.setValue(anim.dur / 1000.0)
        self._add("持续时间(&U):", self.spin_dur)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addLayout(self.form)
        root.addWidget(self.buttons)
        self.retranslate_ui()
        self._start = self._values()

    def _spin(self, least: float, most: float, step: float, decimals: int) -> QDoubleSpinBox:
        spin = QDoubleSpinBox(self)
        spin.setRange(least, most)
        spin.setSingleStep(step)
        spin.setDecimals(decimals)
        return spin

    def _add(self, label: str, widget: QWidget) -> None:
        self.form.addRow(" ", widget)
        self._labels.append((widget, label))

    def _values(self) -> dict[str, Any]:
        return {
            "dir": self.combo_dir.currentData(),
            "amount": self.spin_amount.value(),
            "start": self.combo_start.currentData(),
            "delay": int(round(self.spin_delay.value() * 1000)),
            "dur": int(round(self.spin_dur.value() * 1000)),
        }

    def changes(self) -> dict[str, Any]:
        """Animation fields to change, by name."""
        return {key: value for key, value in self._values().items() if value != self._start[key]}

    def retranslate_ui(self) -> None:
        self.setWindowTitle(effect_display_name(self._anim.cls, self._anim.eff))
        for widget, label in self._labels:
            self.form.labelForField(widget).setText(safe_tr(label))
        for spin in (self.spin_delay, self.spin_dur):
            spin.setSuffix(" " + safe_tr("秒"))


__all__ = ["EffectOptionsDialog"]
