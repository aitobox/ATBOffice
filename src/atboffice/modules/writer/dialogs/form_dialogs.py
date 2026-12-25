# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Small forms: the If and Ask rules, Match Fields, Find Recipient, Signature Line (#961)."""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.models.mailmerge import ADDRESS_FIELDS, MailMergeDataSource
from atboffice.modules.writer.models.merge_rules import OPERATORS


class FormDialog(QDialog):
    """A form over OK and Cancel. OK waits until the ``required`` boxes are filled in."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self.form = QFormLayout()
        self._layout.addLayout(self.form)
        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.button_box.accepted.connect(self.accept)
        self.button_box.rejected.connect(self.reject)
        self._layout.addWidget(self.button_box)
        self.setMinimumWidth(380)

    def add_row(self, widget: QWidget) -> QLabel:
        label = QLabel(self)
        label.setBuddy(widget)
        self.form.addRow(label, widget)
        return label

    def require(self, *boxes: QLineEdit) -> None:
        ok = self.button_box.button(QDialogButtonBox.StandardButton.Ok)

        def sync() -> None:
            ok.setEnabled(all(box.text().strip() for box in boxes))

        for box in boxes:
            box.textChanged.connect(sync)
        sync()

    def retranslate_ui(self) -> None:
        """Set the texts of the buttons; each form adds its title and rows."""
        for button, text in (
            (QDialogButtonBox.StandardButton.Ok, safe_tr("确定")),
            (QDialogButtonBox.StandardButton.Cancel, safe_tr("取消")),
        ):
            self.button_box.button(button).setText(text)


class IfRuleDialog(FormDialog):
    """Rules > If...Then...Else."""

    def __init__(self, fields: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireIfRuleDialog")
        self.combo_field = QComboBox(self)
        self.combo_field.setEditable(True)
        self.combo_field.addItems(fields)
        self.combo_operator = QComboBox(self)
        for operator in OPERATORS:
            self.combo_operator.addItem("", operator)
        self.edit_value = QLineEdit(self)
        self.edit_then = QLineEdit(self)
        self.edit_else = QLineEdit(self)
        self.lbl_field = self.add_row(self.combo_field)
        self.lbl_operator = self.add_row(self.combo_operator)
        self.lbl_value = self.add_row(self.edit_value)
        self.lbl_then = self.add_row(self.edit_then)
        self.lbl_else = self.add_row(self.edit_else)
        self.require(self.combo_field.lineEdit())
        self.retranslate_ui()

    def params(self) -> dict[str, Any]:
        """Parameters of ``quire.mailings.insert_rule``."""
        return {
            "kind": "if",
            "field": self.combo_field.currentText().strip(),
            "operator": self.combo_operator.currentData(),
            "value": self.edit_value.text(),
            "then": self.edit_then.text(),
            "otherwise": self.edit_else.text(),
        }

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("插入 Word 域: IF"))
        self.lbl_field.setText(safe_tr("域名(&F):"))
        self.lbl_operator.setText(safe_tr("比较条件(&C):"))
        self.lbl_value.setText(safe_tr("比较对象(&T):"))
        self.lbl_then.setText(safe_tr("则插入此文字(&I):"))
        self.lbl_else.setText(safe_tr("否则插入此文字(&O):"))
        for i, text in enumerate(
            (
                safe_tr("等于"),
                safe_tr("不等于"),
                safe_tr("小于"),
                safe_tr("大于"),
                safe_tr("小于或等于"),
                safe_tr("大于或等于"),
            )
        ):
            self.combo_operator.setItemText(i, text)


class AskRuleDialog(FormDialog):
    """Rules > Ask."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireAskRuleDialog")
        self.edit_bookmark = QLineEdit(self)
        self.edit_prompt = QLineEdit(self)
        self.edit_default = QLineEdit(self)
        self.check_show = QCheckBox(self)
        self.check_show.setChecked(True)
        self.lbl_bookmark = self.add_row(self.edit_bookmark)
        self.lbl_prompt = self.add_row(self.edit_prompt)
        self.lbl_default = self.add_row(self.edit_default)
        self.form.addRow("", self.check_show)
        self.require(self.edit_bookmark, self.edit_prompt)
        self.retranslate_ui()

    def params(self) -> dict[str, Any]:
        """Parameters of ``quire.mailings.insert_rule``."""
        return {
            "kind": "ask",
            "bookmark": self.edit_bookmark.text().strip(),
            "prompt": self.edit_prompt.text(),
            "default": self.edit_default.text(),
            "show": self.check_show.isChecked(),
        }

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("插入 Word 域: ASK"))
        self.lbl_bookmark.setText(safe_tr("书签(&B):"))
        self.lbl_prompt.setText(safe_tr("提示(&P):"))
        self.lbl_default.setText(safe_tr("默认书签文字(&D):"))
        self.check_show.setText(safe_tr("在此处显示回答(&S)"))


class MatchFieldsDialog(FormDialog):
    """Match Fields: which column holds each part of an address."""

    def __init__(self, source: MailMergeDataSource, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireMatchFieldsDialog")
        self.lbl_intro = QLabel(self)
        self.lbl_intro.setWordWrap(True)
        self._layout.insertWidget(0, self.lbl_intro)
        self.combos: dict[str, QComboBox] = {}
        self._labels: dict[str, QLabel] = {}
        for name in ADDRESS_FIELDS:
            combo = QComboBox(self)
            combo.addItem("", "")
            for column in source.fields:
                combo.addItem(column, column)
            index = source.find_field_index(name)
            combo.setCurrentIndex(index + 1 if index >= 0 else 0)
            self.combos[name] = combo
            self._labels[name] = self.add_row(combo)
        self.retranslate_ui()

    def params(self) -> dict[str, Any]:
        """Parameters of ``quire.mailings.match_fields``."""
        return {"mapping": {name: str(c.currentData()) for name, c in self.combos.items()}}

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("匹配域"))
        self.lbl_intro.setText(
            safe_tr("地址块和问候语使用下列各项。请为每一项选择收件人列表中对应的列。")
        )
        for name, label in self._labels.items():
            label.setText(safe_tr(name))
            self.combos[name].setItemText(0, safe_tr("(不匹配)"))


class FindRecipientDialog(FormDialog):
    """Find Recipient: a text, in one column or in all of them."""

    def __init__(self, fields: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireFindRecipientDialog")
        self.edit_text = QLineEdit(self)
        self.combo_field = QComboBox(self)
        self.combo_field.addItem("", "")
        for name in fields:
            self.combo_field.addItem(name, name)
        self.lbl_text = self.add_row(self.edit_text)
        self.lbl_field = self.add_row(self.combo_field)
        self.require(self.edit_text)
        self.retranslate_ui()

    def params(self) -> dict[str, Any]:
        """Parameters of ``quire.mailings.find_recipient``."""
        return {"text": self.edit_text.text(), "field": str(self.combo_field.currentData())}

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("查找收件人"))
        self.lbl_text.setText(safe_tr("查找内容(&N):"))
        self.lbl_field.setText(safe_tr("查找范围(&L):"))
        self.combo_field.setItemText(0, safe_tr("所有域"))


class SignatureLineDialog(FormDialog):
    """Insert > Signature Line: who is to sign."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QuireSignatureLineDialog")
        self.edit_signer = QLineEdit(self)
        self.edit_title = QLineEdit(self)
        self.edit_email = QLineEdit(self)
        self.lbl_signer = self.add_row(self.edit_signer)
        self.lbl_title = self.add_row(self.edit_title)
        self.lbl_email = self.add_row(self.edit_email)
        self.lbl_note = QLabel(self)
        self.lbl_note.setWordWrap(True)
        self._layout.insertWidget(1, self.lbl_note)
        self.retranslate_ui()

    def params(self) -> dict[str, Any]:
        """Parameters of ``quire.insert.signature_line``."""
        return {
            "signer": self.edit_signer.text(),
            "title": self.edit_title.text(),
            "email": self.edit_email.text(),
        }

    def retranslate_ui(self) -> None:
        super().retranslate_ui()
        self.setWindowTitle(safe_tr("签名设置"))
        self.lbl_signer.setText(safe_tr("建议的签名人(&S):"))
        self.lbl_title.setText(safe_tr("建议的签名人职务(&T):"))
        self.lbl_email.setText(safe_tr("建议的签名人电子邮件地址(&E):"))
        self.lbl_note.setText(safe_tr("签名行供打印后手写签名，不是数字签名。"))


__all__ = [
    "AskRuleDialog",
    "FindRecipientDialog",
    "FormDialog",
    "IfRuleDialog",
    "MatchFieldsDialog",
    "SignatureLineDialog",
]
