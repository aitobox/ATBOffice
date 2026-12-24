# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Phonetic Guide, Enclose Characters and the Asian Layout dialogs (#929).

Each dialog returns the parameters of its ``quire.text.*`` command from ``values()``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.models.asian_layout import MAX_COMBINED

_ALIGNMENTS = (
    ("center", "居中"),
    ("distributeLetter", "0-1-0"),
    ("distributeSpace", "1-2-1"),
    ("left", "左对齐"),
    ("right", "右对齐"),
)
_ENCLOSURES = (
    ("circle", "圆圈 ○"),
    ("square", "正方形 □"),
    ("triangle", "三角形 △"),
    ("diamond", "菱形 ◇"),
)
_BRACKETS = (("round", "( )"), ("square", "[ ]"), ("angle", "〈 〉"), ("curly", "{ }"))


class _TextLayoutDialog(QDialog):
    """A form over OK and Cancel, with a Remove button for text that has the layout."""

    def __init__(self, parent: QWidget | None = None, *, can_remove: bool = False) -> None:
        super().__init__(parent)
        self.removed = False
        self.root = QVBoxLayout(self)
        self.form = QFormLayout()
        self.root.addLayout(self.form)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.btn_remove = QPushButton(self)
        self.btn_remove.clicked.connect(self._remove)
        self.buttons.addButton(self.btn_remove, QDialogButtonBox.ButtonRole.ResetRole)
        self.btn_remove.setVisible(can_remove)  # adding it to the box shows it

    def _finish(self) -> None:
        self.root.addWidget(self.buttons)
        self.retranslate_ui()

    def _remove(self) -> None:
        self.removed = True
        self.accept()

    def _set_ok(self, on: bool) -> None:
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(on)

    def retranslate_ui(self) -> None:
        self.btn_remove.setText(safe_tr("移除(&R)"))


def _fill(combo: QComboBox, rows: Sequence[tuple[str, str]]) -> None:
    """Set the translated entries of ``combo`` and keep the chosen one."""
    chosen = combo.currentData()
    combo.clear()
    for key, label in rows:
        combo.addItem(safe_tr(label), key)
    combo.setCurrentIndex(max(0, combo.findData(chosen)))


class PhoneticGuideDialog(_TextLayoutDialog):
    """Base text on the left, its reading on the right; one row a character or a group."""

    def __init__(
        self,
        guides: Sequence[tuple[str, str]],
        size: float,
        alignment: str = "distributeSpace",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.text = "".join(base for base, _reading in guides)
        self.table = QTableWidget(0, 2, self)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.root.insertWidget(0, self.table)
        self.btn_group = QPushButton(self)
        self.btn_mono = QPushButton(self)
        self.btn_clear = QPushButton(self)
        row = QHBoxLayout()
        for button, run in (
            (self.btn_group, self.group),
            (self.btn_mono, self.mono),
            (self.btn_clear, self.clear_readings),
        ):
            button.setAutoDefault(False)
            button.clicked.connect(run)
            row.addWidget(button)
        self.root.insertLayout(1, row)
        self.combo_align = QComboBox(self)
        self.combo_align.addItem("", alignment)
        self.spin_size = QDoubleSpinBox(self)
        self.spin_size.setRange(1.0, 1638.0)
        self.spin_size.setDecimals(1)
        self.spin_size.setSingleStep(0.5)
        self.spin_size.setValue(size)
        self.form.addRow(" ", self.combo_align)
        self.form.addRow(" ", self.spin_size)
        self._show(guides)
        self._finish()
        self.resize(380, 380)

    def _show(self, guides: Sequence[tuple[str, str]]) -> None:
        self.table.setRowCount(len(guides))
        for row, (base, reading) in enumerate(guides):
            cell = QTableWidgetItem(base)
            cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, 0, cell)
            self.table.setItem(row, 1, QTableWidgetItem(reading))
        if guides:
            self.table.setCurrentCell(0, 1)

    def guides(self) -> list[list[str]]:
        rows = range(self.table.rowCount())
        return [[self.table.item(r, c).text() for c in (0, 1)] for r in rows]

    def group(self) -> None:
        """One reading for the whole text."""
        self._show([(self.text, " ".join(r for _b, r in self.guides() if r))])

    def mono(self) -> None:
        """A reading for each character; a reading with as many parts is dealt out."""
        parts = " ".join(r for _b, r in self.guides() if r).split()
        if len(parts) != len(self.text):
            parts = [""] * len(self.text)
        self._show(list(zip(self.text, parts)))

    def clear_readings(self) -> None:
        self._show([(base, "") for base, _reading in self.guides()])

    def values(self) -> dict[str, Any]:
        return {
            "guides": self.guides(),
            "alignment": self.combo_align.currentData(),
            "size": self.spin_size.value(),
        }

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("拼音指南"))
        self.table.setHorizontalHeaderLabels([safe_tr("基准文字"), safe_tr("拼音文字")])
        self.btn_group.setText(safe_tr("组合(&G)"))
        self.btn_mono.setText(safe_tr("单字(&M)"))
        self.btn_clear.setText(safe_tr("清除读音(&C)"))
        _fill(self.combo_align, _ALIGNMENTS)
        self.form.labelForField(self.combo_align).setText(safe_tr("对齐方式(&L):"))
        self.form.labelForField(self.spin_size).setText(safe_tr("字号(&S):"))
        self.spin_size.setSuffix(" " + safe_tr("磅"))


class EncloseDialog(_TextLayoutDialog):
    """The character, its enclosure, and which of the two changes its size."""

    def __init__(
        self,
        text: str = "",
        enclosure: str = "circle",
        *,
        editing: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent, can_remove=editing)
        self.radio_enlarge = QRadioButton(self)
        self.radio_shrink = QRadioButton(self)
        self.radio_enlarge.setChecked(True)
        self.root.insertWidget(0, self.radio_enlarge)
        self.root.insertWidget(1, self.radio_shrink)
        self.edit_text = QLineEdit(text, self)
        self.edit_text.setMaxLength(2)
        self.edit_text.textChanged.connect(self._check)
        self.combo_shape = QComboBox(self)
        self.combo_shape.addItem("", enclosure)
        self.form.addRow(" ", self.edit_text)
        self.form.addRow(" ", self.combo_shape)
        self._finish()
        self._check()

    def _check(self) -> None:
        text = self.edit_text.text().strip()
        wide = any(ord(c) >= 0x1100 for c in text)
        self._set_ok(1 <= len(text) <= (1 if wide else 2) and not set(text) & set("()\\,;"))

    def values(self) -> dict[str, Any]:
        return {
            "enclosure": "none" if self.removed else self.combo_shape.currentData(),
            "enlarge": self.radio_enlarge.isChecked(),
            "text": self.edit_text.text().strip(),
        }

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("带圈字符"))
        self.radio_enlarge.setText(safe_tr("增大圈号(&E)"))
        self.radio_shrink.setText(safe_tr("缩小文字(&S)"))
        self.form.labelForField(self.edit_text).setText(safe_tr("文字(&T):"))
        self.form.labelForField(self.combo_shape).setText(safe_tr("圈号(&N):"))
        _fill(self.combo_shape, _ENCLOSURES)


class CombineCharactersDialog(_TextLayoutDialog):
    """Combine the selected characters; the text itself is changed in the document."""

    def __init__(self, text: str, *, editing: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent, can_remove=editing)
        self.label_text = QLabel(text, self)
        self.label_hint = QLabel(self)
        self.form.addRow(" ", self.label_text)
        self.root.insertWidget(1, self.label_hint)
        self._finish()
        self._set_ok(2 <= len(text) <= MAX_COMBINED and not set(text) & set("()\\,;"))

    def values(self) -> dict[str, Any]:
        return {"remove": self.removed}

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("合并字符"))
        self.form.labelForField(self.label_text).setText(safe_tr("文字:"))
        self.label_hint.setText(safe_tr("最多可合并 {0} 个字符", MAX_COMBINED))


class TwoLinesDialog(_TextLayoutDialog):
    """Two lines in one, with or without brackets."""

    def __init__(
        self,
        text: str,
        brackets: str = "none",
        *,
        editing: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent, can_remove=editing)
        self.label_text = QLabel(text, self)
        self.label_text.setWordWrap(True)
        self.check_brackets = QCheckBox(self)
        self.check_brackets.setChecked(brackets != "none")
        self.combo_brackets = QComboBox(self)
        for key, label in _BRACKETS:
            self.combo_brackets.addItem(label, key)
        self.combo_brackets.setCurrentIndex(max(0, self.combo_brackets.findData(brackets)))
        self.combo_brackets.setEnabled(brackets != "none")
        self.check_brackets.toggled.connect(self.combo_brackets.setEnabled)
        self.form.addRow(" ", self.label_text)
        self.root.insertWidget(1, self.check_brackets)
        self.brackets_form = QFormLayout()
        self.brackets_form.addRow(" ", self.combo_brackets)
        self.root.insertLayout(2, self.brackets_form)
        self._finish()

    def values(self) -> dict[str, Any]:
        if self.removed:
            return {"remove": True}
        used = self.check_brackets.isChecked()
        return {"brackets": self.combo_brackets.currentData() if used else "none"}

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("双行合一"))
        self.form.labelForField(self.label_text).setText(safe_tr("文字:"))
        self.check_brackets.setText(safe_tr("带括号(&E)"))
        self.brackets_form.labelForField(self.combo_brackets).setText(safe_tr("括号样式(&B):"))


class FitTextDialog(_TextLayoutDialog):
    """The width of the text now, and the width to fit it into."""

    def __init__(
        self,
        natural: float,
        width: float | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent, can_remove=width is not None)
        self.label_now = QLabel(self)
        self.natural = natural
        self.spin_width = QDoubleSpinBox(self)
        self.spin_width.setRange(1.0, 1584.0)
        self.spin_width.setDecimals(1)
        self.spin_width.setValue(natural if width is None else width)
        self.form.addRow(" ", self.label_now)
        self.form.addRow(" ", self.spin_width)
        self._finish()

    def values(self) -> dict[str, Any]:
        return {"width": None if self.removed else self.spin_width.value()}

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("调整宽度"))
        self.label_now.setText(safe_tr("{0} 磅", f"{self.natural:.1f}"))
        self.form.labelForField(self.label_now).setText(safe_tr("当前文字宽度:"))
        self.form.labelForField(self.spin_width).setText(safe_tr("新文字宽度(&T):"))
        self.spin_width.setSuffix(" " + safe_tr("磅"))


__all__ = [
    "CombineCharactersDialog",
    "EncloseDialog",
    "FitTextDialog",
    "PhoneticGuideDialog",
    "TwoLinesDialog",
]
