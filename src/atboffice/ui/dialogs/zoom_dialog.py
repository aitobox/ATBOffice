# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View > Zoom, the same dialog in every editor: a preset, a fit, or any percentage."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QGroupBox,
    QLabel,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr

PRESETS = (400, 200, 150, 100, 75, 50, 33, 25)


class ZoomDialog(QDialog):
    """Asks for a zoom between ``minimum`` and ``maximum`` percent.

    ``fits`` are the ways the editor can fit its document to the window, each a key and
    its Chinese label; ``fit`` is the one in use now, if any.
    """

    def __init__(
        self,
        percent: float,
        *,
        minimum: int = 10,
        maximum: int = 400,
        fits: Sequence[tuple[str, str]] = (),
        fit: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._fits = tuple(fits)
        self.group = QGroupBox(self)
        grid = QGridLayout(self.group)
        self.buttons = QButtonGroup(self)
        self.preset_radios: dict[int, QRadioButton] = {}
        self.fit_radios: dict[str, QRadioButton] = {}
        now = max(minimum, min(maximum, round(percent)))

        for row, value in enumerate(p for p in PRESETS if minimum <= p <= maximum):
            radio = QRadioButton(f"{value}%", self.group)
            self.buttons.addButton(radio)
            self.preset_radios[value] = radio
            grid.addWidget(radio, row % 4, row // 4)
        for row, (key, _label) in enumerate(self._fits):
            radio = QRadioButton(self.group)
            self.buttons.addButton(radio)
            self.fit_radios[key] = radio
            grid.addWidget(radio, row, 2)

        self.spin = QSpinBox(self.group)
        self.spin.setRange(minimum, maximum)
        self.spin.setSuffix("%")
        self.spin.setValue(now)
        self.label = QLabel(self.group)
        self.label.setBuddy(self.spin)
        grid.addWidget(self.label, 4, 0)
        grid.addWidget(self.spin, 4, 1, 1, 2)

        if fit in self.fit_radios:
            self.fit_radios[fit].setChecked(True)
        elif now in self.preset_radios:
            self.preset_radios[now].setChecked(True)
        for value, radio in self.preset_radios.items():
            radio.toggled.connect(lambda on, v=value: on and self.spin.setValue(v))
        self.spin.valueChanged.connect(self._match_preset)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        root = QVBoxLayout(self)
        root.addWidget(self.group)
        root.addWidget(self.button_box)
        self.retranslate_ui()
        self.spin.selectAll()
        self.spin.setFocus()

    def _match_preset(self, value: int) -> None:
        """A typed percentage takes the choice over from the radio buttons."""
        radio = self.preset_radios.get(value)
        if radio is not None:
            radio.setChecked(True)
            return
        self.buttons.setExclusive(False)
        for button in self.buttons.buttons():
            button.setChecked(False)
        self.buttons.setExclusive(True)

    def choice(self) -> int | str:
        """The percentage, or the key of the fit chosen."""
        for key, radio in self.fit_radios.items():
            if radio.isChecked():
                return key
        return self.spin.value()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("显示比例"))
        self.group.setTitle(safe_tr("缩放到"))
        self.label.setText(safe_tr("百分比(&E):"))
        for key, label in self._fits:
            self.fit_radios[key].setText(safe_tr(label))
        for which, text in (
            (QDialogButtonBox.StandardButton.Ok, "确定"),
            (QDialogButtonBox.StandardButton.Cancel, "取消"),
        ):
            button = self.button_box.button(which)
            if button is not None:
                button.setText(safe_tr(text))
