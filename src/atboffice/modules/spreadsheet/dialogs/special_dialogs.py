# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Go To Special and Fill > Series dialogs (issue 606, L19)."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.models.special_cells import GOTO_SPECIAL_KINDS

# zh-CN source labels of the Go To Special choices, in GOTO_SPECIAL_KINDS order.
_SPECIAL_LABELS = (
    "批注(&C)",
    "常量(&O)",
    "公式(&F)",
    "空值(&K)",
    "当前区域(&R)",
    "最后一个单元格(&S)",
    "数据有效性(&V)",
    "条件格式(&T)",
)


def _buttons(dlg: QDialog) -> QDialogButtonBox:
    box = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dlg
    )
    box.accepted.connect(dlg.accept)
    box.rejected.connect(dlg.reject)
    return box


class GoToSpecialDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.group = QButtonGroup(self)
        self.radios: list[QRadioButton] = []
        for i, _kind in enumerate(GOTO_SPECIAL_KINDS):
            radio = QRadioButton(self)
            self.group.addButton(radio, i)
            self.radios.append(radio)
            layout.addWidget(radio)
        self.radios[0].setChecked(True)
        layout.addWidget(_buttons(self))
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("定位条件"))
        for radio, label in zip(self.radios, _SPECIAL_LABELS, strict=True):
            radio.setText(safe_tr(label))

    def kind(self) -> str:
        return GOTO_SPECIAL_KINDS[max(0, self.group.checkedId())]


class SeriesDialog(QDialog):
    def __init__(self, in_rows: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.grp_in = QGroupBox(self)
        v_in = QVBoxLayout(self.grp_in)
        self.radio_rows = QRadioButton(self.grp_in)
        self.radio_cols = QRadioButton(self.grp_in)
        (self.radio_rows if in_rows else self.radio_cols).setChecked(True)
        v_in.addWidget(self.radio_rows)
        v_in.addWidget(self.radio_cols)
        self.grp_type = QGroupBox(self)
        v_type = QVBoxLayout(self.grp_type)
        self.radio_linear = QRadioButton(self.grp_type)
        self.radio_growth = QRadioButton(self.grp_type)
        self.radio_linear.setChecked(True)
        v_type.addWidget(self.radio_linear)
        v_type.addWidget(self.radio_growth)
        row.addWidget(self.grp_in)
        row.addWidget(self.grp_type)
        layout.addLayout(row)
        form = QFormLayout()
        self.spin_step = QDoubleSpinBox(self)
        self.spin_step.setRange(-1e9, 1e9)
        self.spin_step.setDecimals(4)
        self.spin_step.setValue(1)
        self.edit_stop = QLineEdit(self)
        self.form = form
        form.addRow("", self.spin_step)
        form.addRow("", self.edit_stop)
        layout.addLayout(form)
        layout.addWidget(_buttons(self))
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("序列"))
        self.grp_in.setTitle(safe_tr("序列产生在"))
        self.radio_rows.setText(safe_tr("行(&R)"))
        self.radio_cols.setText(safe_tr("列(&C)"))
        self.grp_type.setTitle(safe_tr("类型"))
        self.radio_linear.setText(safe_tr("等差序列(&L)"))
        self.radio_growth.setText(safe_tr("等比序列(&G)"))
        self.form.labelForField(self.spin_step).setText(safe_tr("步长值(&S):"))
        self.form.labelForField(self.edit_stop).setText(safe_tr("终止值(&O):"))

    def options(self) -> dict[str, Any]:
        try:
            stop: float | None = float(self.edit_stop.text())
        except ValueError:
            stop = None
        return {
            "in_rows": self.radio_rows.isChecked(),
            "kind": "growth" if self.radio_growth.isChecked() else "linear",
            "step": self.spin_step.value(),
            "stop": stop,
        }


def ask_goto_special(parent: QWidget | None = None) -> str | None:
    dlg = GoToSpecialDialog(parent)
    return dlg.kind() if dlg.exec() == QDialog.DialogCode.Accepted else None


def ask_series(in_rows: bool, parent: QWidget | None = None) -> dict[str, Any] | None:
    dlg = SeriesDialog(in_rows, parent)
    return dlg.options() if dlg.exec() == QDialog.DialogCode.Accepted else None
